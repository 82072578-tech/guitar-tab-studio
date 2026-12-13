"""backend.audio_io 单元测试：多格式解码、混单/重采样、异常与临时文件清理。

测试自包含：用标准库 ``wave`` 生成 44.1 kHz 立体声 WAV，再用本地 ffmpeg 转成
mp3/flac/ogg/m4a；所有产物都写入临时目录。SPEC §4.1 / §9.1。
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import audio_io  # noqa: E402


def write_pcm_wav(path: Path, samples: np.ndarray, sr: int) -> None:
    """把 float 波形写成 16-bit PCM WAV；一维视为单声道，二维视为 (帧, 声道)。"""
    data = np.asarray(samples, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, None]
    if data.ndim != 2:
        raise ValueError("samples 必须是一维或二维数组")
    channels = data.shape[1]
    pcm = np.clip(data, -1.0, 1.0)
    pcm = np.round(pcm * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(2)
        handle.setframerate(int(sr))
        handle.writeframes(pcm.tobytes())


def encode_with_ffmpeg(src: Path, dst: Path) -> None:
    """用参数列表调用 ffmpeg 生成测试格式（绝不 shell 字符串拼接）。"""
    ffmpeg = audio_io.ffmpeg_path()
    if ffmpeg is None:
        raise unittest.SkipTest("未找到 ffmpeg")
    codec = {
        ".mp3": ["-c:a", "libmp3lame", "-b:a", "192k"],
        ".flac": ["-c:a", "flac"],
        ".ogg": ["-c:a", "libvorbis", "-q:a", "5"],
        ".m4a": ["-c:a", "aac", "-b:a", "192k"],
        ".wav": ["-c:a", "pcm_s16le"],
    }[dst.suffix.lower()]
    args = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src),
        *codec,
        str(dst),
    ]
    completed = subprocess.run(args, capture_output=True, timeout=120)
    if completed.returncode != 0:
        stderr = completed.stderr.decode("utf-8", "replace")[-400:]
        raise RuntimeError(f"测试素材编码失败：{dst.name}：{stderr}")


class AudioIoTestBase(unittest.TestCase):
    """公共素材：2.0 s / 44.1 kHz / 立体声 WAV 与各格式转码。"""

    SRC_SR = 44100
    DURATION = 2.0
    LEFT_AMP = 0.6
    RIGHT_AMP = 0.2

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="guitar-tab-audio-test-")
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.tmp = Path(cls._tmp.name)

        n = int(cls.SRC_SR * cls.DURATION)
        t = np.arange(n, dtype=np.float64) / cls.SRC_SR
        left = cls.LEFT_AMP * np.sin(2.0 * np.pi * 441.0 * t)
        right = cls.RIGHT_AMP * np.sin(2.0 * np.pi * 441.0 * t)
        cls.stereo = np.column_stack([left, right])
        cls.src_stereo = cls.tmp / "src_stereo_44k.wav"
        write_pcm_wav(cls.src_stereo, cls.stereo, cls.SRC_SR)

        cls.formats: dict[str, Path] = {".wav": cls.src_stereo}
        if audio_io.ffmpeg_path() is not None:
            for ext in (".mp3", ".flac", ".ogg", ".m4a"):
                dst = cls.tmp / f"src_44k{ext}"
                encode_with_ffmpeg(cls.src_stereo, dst)
                cls.formats[ext] = dst


class LoadAudioTest(AudioIoTestBase):
    def test_dtypes_and_normalization(self) -> None:
        samples, sr = audio_io.load_audio(str(self.src_stereo))
        self.assertEqual(sr, audio_io.SR)
        self.assertEqual(samples.dtype, np.float64)  # SPEC §4.1：float64
        self.assertEqual(samples.ndim, 1)
        self.assertLessEqual(float(np.max(np.abs(samples))), 1.0)
        # 左 0.6 / 右 0.2 混单后约 0.4，允许重采样与量化误差
        self.assertAlmostEqual(float(np.max(np.abs(samples))), 0.4, delta=0.05)

    def test_stereo_downmix_and_resample_duration(self) -> None:
        samples, sr = audio_io.load_audio(str(self.src_stereo))
        self.assertEqual(sr, 22050)
        duration = samples.size / float(sr)
        self.assertLess(abs(duration - self.DURATION), 0.05)
        # 降采样后仍应是 441 Hz 正弦，不出现直流/静音
        self.assertGreater(float(np.sqrt(np.mean(samples**2))), 0.1)
        self.assertLess(float(np.mean(np.abs(samples))), 0.4)

    def test_all_supported_formats(self) -> None:
        if audio_io.ffmpeg_path() is None:
            self.skipTest("需要 ffmpeg 生成 mp3/flac/ogg/m4a 素材")
        for ext, path in self.formats.items():
            with self.subTest(ext=ext):
                samples, sr = audio_io.load_audio(str(path))
                self.assertEqual(sr, 22050)
                self.assertEqual(samples.dtype, np.float64)
                self.assertEqual(samples.ndim, 1)
                self.assertLessEqual(float(np.max(np.abs(samples))), 1.0)
                duration = samples.size / float(sr)
                self.assertLess(
                    abs(duration - self.DURATION),
                    0.05,
                    f"{ext} 解码时长 {duration:.3f}s 与源 2.0s 误差过大",
                )

    def test_missing_file_raises(self) -> None:
        with self.assertRaises(audio_io.AudioDecodeError):
            audio_io.load_audio(str(self.tmp / "no_such_file.wav"))

    def test_empty_file_raises(self) -> None:
        empty = self.tmp / "empty.wav"
        empty.write_bytes(b"")
        with self.assertRaises(audio_io.AudioDecodeError) as ctx:
            audio_io.load_audio(str(empty))
        self.assertIn("空", str(ctx.exception))

    def test_corrupt_wav_raises(self) -> None:
        bad = self.tmp / "corrupt.wav"
        bad.write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt not-really-audio")
        with self.assertRaises(audio_io.AudioDecodeError):
            audio_io.load_audio(str(bad))

    def test_corrupt_mp3_raises(self) -> None:
        if audio_io.ffmpeg_path() is None:
            self.skipTest("需要 ffmpeg 走解码失败路径")
        bad = self.tmp / "corrupt.mp3"
        bad.write_bytes(b"\x00\x01\x02 not an mp3 at all")
        with self.assertRaises(audio_io.AudioDecodeError):
            audio_io.load_audio(str(bad))

    def test_unsupported_extension_raises(self) -> None:
        weird = self.tmp / "note.txt"
        weird.write_text("hello", encoding="utf-8")
        with self.assertRaises(audio_io.AudioDecodeError) as ctx:
            audio_io.load_audio(str(weird))
        self.assertIn("不支持", str(ctx.exception))

    def test_silence_is_allowed_but_short_audio_rejected(self) -> None:
        silence = np.zeros(int(44100 * 0.5))
        path = self.tmp / "silence_short.wav"
        write_pcm_wav(path, silence, 44100)
        samples, sr = audio_io.load_audio(str(path))
        self.assertEqual(sr, 22050)
        self.assertEqual(samples.size, int(22050 * 0.5))
        self.assertEqual(float(np.max(np.abs(samples))), 0.0)

        tiny = self.tmp / "tiny.wav"
        write_pcm_wav(tiny, np.zeros(100), 44100)
        with self.assertRaises(audio_io.AudioDecodeError):
            audio_io.load_audio(str(tiny))

    def test_invalid_sample_rate_rejected(self) -> None:
        for bad_sr in (0, -1, 100):
            with self.subTest(bad_sr=bad_sr):
                with self.assertRaises(ValueError):
                    audio_io.load_audio(str(self.src_stereo), sample_rate=bad_sr)

    def test_wav_readable_without_ffmpeg(self) -> None:
        with mock.patch("backend.audio_io.ffmpeg_path", return_value=None):
            samples, sr = audio_io.load_audio(str(self.src_stereo))
        self.assertEqual(sr, 22050)
        self.assertGreater(samples.size, 0)


class DecodeToWavTest(AudioIoTestBase):
    def test_decodes_to_16bit_mono_target_rate(self) -> None:
        out_dir = self.tmp / "decoded"
        path = Path(audio_io.decode_to_wav(str(self.src_stereo), str(out_dir), 22050))
        self.assertTrue(path.is_file())
        with wave.open(str(path), "rb") as handle:
            self.assertEqual(handle.getnchannels(), 1)
            self.assertEqual(handle.getsampwidth(), 2)
            self.assertEqual(handle.getframerate(), 22050)
            duration = handle.getnframes() / float(handle.getframerate())
        self.assertLess(abs(duration - self.DURATION), 0.05)
        path.unlink()
        self.assertEqual(list(out_dir.glob("*.wav")), [])

    def test_missing_ffmpeg_gives_readable_error_and_clean_dir(self) -> None:
        out_dir = self.tmp / "no_ffmpeg"
        out_dir.mkdir(exist_ok=True)
        with mock.patch("backend.audio_io.ffmpeg_path", return_value=None):
            with self.assertRaises(audio_io.AudioDecodeError) as ctx:
                audio_io.decode_to_wav(str(self.src_stereo), str(out_dir))
        message = str(ctx.exception)
        self.assertIn("ffmpeg", message)
        self.assertIn("FFMPEG", message)
        self.assertEqual(list(out_dir.iterdir()), [])

    def test_ffmpeg_called_with_argument_list(self) -> None:
        out_dir = self.tmp / "arg_list"
        out_dir.mkdir(exist_ok=True)
        ffmpeg = audio_io.ffmpeg_path()
        if ffmpeg is None:
            self.skipTest("未找到 ffmpeg")
        with mock.patch.object(audio_io.subprocess, "run", side_effect=OSError("mock")):
            with self.assertRaises(audio_io.AudioDecodeError) as ctx:
                audio_io.decode_to_wav(str(self.src_stereo), str(out_dir))
        self.assertIn("无法启动 ffmpeg", str(ctx.exception))
        # 失败路径不残留半成品
        self.assertEqual(list(out_dir.iterdir()), [])

    def test_ffmpeg_args_are_list_and_have_nostdin(self) -> None:
        out_dir = self.tmp / "args"
        out_dir.mkdir(exist_ok=True)
        ffmpeg = audio_io.ffmpeg_path()
        if ffmpeg is None:
            self.skipTest("未找到 ffmpeg")
        captured: dict[str, object] = {}

        def fake_run(args, **kwargs):  # noqa: ANN001 - 模拟 subprocess.run
            captured["args"] = args
            captured["kwargs"] = kwargs
            raise OSError("mock stop")

        with mock.patch.object(audio_io.subprocess, "run", side_effect=fake_run):
            with self.assertRaises(audio_io.AudioDecodeError):
                audio_io.decode_to_wav(str(self.src_stereo), str(out_dir))
        args = captured["args"]
        self.assertIsInstance(args, list)
        self.assertEqual(args[0], ffmpeg)
        self.assertIn("-nostdin", args)
        self.assertIn("-i", args)
        self.assertIn("-ar", args)
        self.assertIn("22050", args)
        self.assertIn("-ac", args)
        self.assertIn("1", args)

    def test_failure_path_cleans_partial_output(self) -> None:
        out_dir = self.tmp / "partial"
        out_dir.mkdir(exist_ok=True)
        bad = self.tmp / "bad_input.mp3"
        bad.write_bytes(b"\x00garbage")
        if audio_io.ffmpeg_path() is None:
            self.skipTest("需要 ffmpeg 走失败路径")
        with self.assertRaises(audio_io.AudioDecodeError):
            audio_io.decode_to_wav(str(bad), str(out_dir))
        self.assertEqual(list(out_dir.glob("*.wav")), [])


class ProbeDurationTest(AudioIoTestBase):
    def test_wav_header_duration(self) -> None:
        self.assertAlmostEqual(audio_io.probe_duration(str(self.src_stereo)), 2.0, delta=0.01)

    def test_mp3_duration(self) -> None:
        if audio_io.ffmpeg_path() is None:
            self.skipTest("需要 ffmpeg 探测非 WAV 时长")
        self.assertAlmostEqual(
            audio_io.probe_duration(str(self.formats[".mp3"])), 2.0, delta=0.05
        )

    def test_missing_file_raises(self) -> None:
        with self.assertRaises(audio_io.AudioDecodeError):
            audio_io.probe_duration(str(self.tmp / "missing.mp3"))


if __name__ == "__main__":
    unittest.main()
