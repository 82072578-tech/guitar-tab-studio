"""Windows 移植性回归：脚本/后端不得写死用户目录，必须支持环境变量覆盖。"""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend import audio_io

ROOT = Path(__file__).resolve().parents[1]
HARDCODED_USER_PATH = re.compile(r"[A-Za-z]:\\Users\\[^\\\s\"']+", re.IGNORECASE)


class LauncherScriptsTest(unittest.TestCase):
    """py.cmd / setup_deps.cmd / start-desktop.cmd 的发现逻辑。"""

    def test_py_cmd_supports_environment_and_fallbacks(self) -> None:
        text = (ROOT / "py.cmd").read_text(encoding="utf-8")
        for token in (
            "GUITARTAB_PYTHON",
            ".venv\\Scripts\\python.exe",
            "py.exe -3",
            "where python.exe",
            "try_dsh",
            "import numpy",
            "setup_deps.cmd",
        ):
            self.assertIn(token, text, token)
        # 防回归：在本目录下裸 "py" 会命中 py.cmd 自身并递归，必须用 .exe。
        self.assertNotIn("py -3", text)
        self.assertNotIn("where py >", text)

    def test_setup_deps_discovers_python_and_reports_ffmpeg(self) -> None:
        text = (ROOT / "setup_deps.cmd").read_text(encoding="utf-8")
        for token in ("GUITARTAB_PYTHON", "py.exe -3", "venv", "requirements.txt", "ffmpeg"):
            self.assertIn(token, text, token)
        self.assertIn("backend.audio_io", text)
        self.assertNotIn("py -3", text)

    def test_start_desktop_supports_pythonw_fallbacks(self) -> None:
        text = (ROOT / "start-desktop.cmd").read_text(encoding="utf-8")
        for token in (
            "GUITARTAB_PYTHONW",
            ".venv\\Scripts\\pythonw.exe",
            "pyw.exe -3",
            "where pythonw.exe",
            "py.cmd",
        ):
            self.assertIn(token, text, token)
        self.assertNotIn("pyw -3", text)

    def test_posix_scripts_support_environment_and_fallbacks(self) -> None:
        py_sh = (ROOT / "py.sh").read_text(encoding="utf-8")
        for token in (
            "GUITARTAB_PYTHON",
            "GT_PYTHON",
            ".venv/bin/python",
            "python3",
            "import numpy",
            "setup_deps.sh",
            "PYTHONPATH",
        ):
            self.assertIn(token, py_sh, token)
        for name in ("start.sh", "start-mobile.sh"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("py.sh", text, name)
            self.assertIn("run.py", text, name)
        self.assertIn("--lan", (ROOT / "start-mobile.sh").read_text(encoding="utf-8"))
        desktop_sh = (ROOT / "start-desktop.sh").read_text(encoding="utf-8")
        for token in ("GUITARTAB_PYTHONW", "GT_PYTHONW", ".venv/bin/python", "python3", "desktop.py"):
            self.assertIn(token, desktop_sh, token)
        setup_sh = (ROOT / "setup_deps.sh").read_text(encoding="utf-8")
        for token in ("GUITARTAB_PYTHON", "python3", "venv", "requirements.txt", "ffmpeg", "backend.audio_io", "GUITARTAB_FFMPEG"):
            self.assertIn(token, setup_sh, token)

    def test_code_has_no_hardcoded_user_profile_paths(self) -> None:
        candidates = [
            ROOT / "py.cmd",
            ROOT / "setup_deps.cmd",
            ROOT / "start-desktop.cmd",
            ROOT / "start.cmd",
            ROOT / "start-mobile.cmd",
            ROOT / "py.sh",
            ROOT / "setup_deps.sh",
            ROOT / "start-desktop.sh",
            ROOT / "start.sh",
            ROOT / "start-mobile.sh",
            ROOT / "backend" / "audio_io.py",
            ROOT / "backend" / "mic_record.py",
            ROOT / "desktop.py",
            ROOT / "android" / "build_apk.ps1",
            ROOT / "android" / "tools" / "make_icons.py",
        ]
        for path in candidates:
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(
                HARDCODED_USER_PATH.search(text),
                f"hardcoded user path found in {path.relative_to(ROOT)}",
            )


class FfmpegDiscoveryTest(unittest.TestCase):
    """ffmpeg 候选发现：环境变量优先、支持目录、无写死路径。"""

    def test_env_file_candidate_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "ffmpeg.exe"
            fake.write_bytes(b"stub")
            with mock.patch.dict(os.environ, {"GUITARTAB_FFMPEG": str(fake)}, clear=False):
                self.assertEqual(audio_io.ffmpeg_path(), str(fake.resolve()))

    def test_env_directory_candidate_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "ffmpeg.exe"
            fake.write_bytes(b"stub")
            with mock.patch.dict(os.environ, {"GUITARTAB_FFMPEG": tmp}, clear=False):
                self.assertEqual(audio_io.ffmpeg_path(), str(fake.resolve()))

    def test_legacy_ffmpeg_env_still_works(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "ffmpeg.exe"
            fake.write_bytes(b"stub")
            with mock.patch.dict(os.environ, {"FFMPEG": str(fake)}, clear=False):
                self.assertEqual(audio_io.ffmpeg_path(), str(fake.resolve()))

    def test_project_tools_directory_is_a_candidate(self) -> None:
        candidates = audio_io._candidate_ffmpeg_paths()
        joined = "\n".join(candidates).replace("/", "\\")
        self.assertIn("tools\\ffmpeg", joined)


class AndroidBuildScriptTest(unittest.TestCase):
    def test_build_script_is_parameterized(self) -> None:
        text = (ROOT / "android" / "build_apk.ps1").read_text(encoding="utf-8")
        for token in (
            "ANDROID_SDK_ROOT",
            "ANDROID_HOME",
            "JAVA_HOME",
            "GT_ANDROID_BUILD",
            "versionCode",
            "versionName",
            "Get-FileHash",
            "SHA256SUMS.txt",
        ):
            self.assertIn(token, text, token)

    def test_manifest_version_and_icon_script_are_portable(self) -> None:
        manifest = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertNotRegex(manifest, HARDCODED_USER_PATH.pattern)
        icons = (ROOT / "android" / "tools" / "make_icons.py").read_text(encoding="utf-8")
        self.assertIn("GUITARTAB_ICON", icons)
        self.assertNotRegex(icons, HARDCODED_USER_PATH.pattern)


if __name__ == "__main__":
    unittest.main()
