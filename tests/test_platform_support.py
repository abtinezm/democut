"""Cross-platform plumbing, with Windows driven by simulation.

Windows is not available on this machine. These tests pin the *lookup tables
and string handling* that Windows support depends on, by forcing the OS with
``DEMOCUT_FAKE_OS``. They cannot prove that a real Windows box behaves this
way -- see the Windows section of STATUS.md.
"""

from __future__ import annotations

import os
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import EnvironmentCase

from democut import platform_support as plat


class OsDetectionTests(EnvironmentCase):
    def test_fake_os_overrides_detection(self):
        self.set_env(DEMOCUT_FAKE_OS="win32")
        self.assertEqual(plat.current_os(), "win32")
        self.assertTrue(plat.is_windows())
        self.set_env(DEMOCUT_FAKE_OS="linux")
        self.assertFalse(plat.is_windows())

    def test_real_detection_without_the_override(self):
        self.set_env(DEMOCUT_FAKE_OS=None)
        self.assertIn(plat.current_os(), ("darwin", "win32", "linux"))


class ExecutableNameTests(unittest.TestCase):
    def test_windows_tries_exe_first(self):
        self.assertEqual(plat.executable_names("ffmpeg", "win32")[0], "ffmpeg.exe")
        self.assertIn("ffmpeg", plat.executable_names("ffmpeg", "win32"))

    def test_posix_uses_the_bare_name(self):
        self.assertEqual(plat.executable_names("ffmpeg", "darwin"), ["ffmpeg"])


class CandidatePathTests(EnvironmentCase):
    def test_windows_covers_the_three_package_managers(self):
        self.set_env(
            LOCALAPPDATA=r"C:\Users\Élodie\AppData\Local",
            ProgramData=r"C:\ProgramData",
            USERPROFILE=r"C:\Users\Élodie",
            ProgramFiles=r"C:\Program Files",
        )
        paths = plat.candidate_paths("ffmpeg", "win32")
        joined = "\n".join(paths)
        self.assertIn(r"WinGet\Links\ffmpeg.exe", joined)        # winget
        self.assertIn(r"chocolatey\bin\ffmpeg.exe", joined)      # Chocolatey
        self.assertIn(r"scoop\shims\ffmpeg.exe", joined)         # Scoop
        self.assertIn(r"C:\ffmpeg\bin\ffmpeg.exe", joined)       # manual unzip
        self.assertTrue(all("/" not in path for path in paths),
                        "Windows candidates must use backslashes")

    def test_windows_expands_environment_variables(self):
        self.set_env(LOCALAPPDATA=r"C:\Users\Élodie\AppData\Local")
        paths = plat.candidate_paths("ffmpeg", "win32")
        self.assertTrue(any("Élodie" in path for path in paths))
        self.assertFalse(any("%LOCALAPPDATA%" in path for path in paths))

    def test_macos_covers_homebrew(self):
        paths = plat.candidate_paths("ffmpeg", "darwin")
        self.assertIn("/opt/homebrew/bin/ffmpeg", paths)

    def test_every_os_has_candidates(self):
        for os_name in ("win32", "darwin", "linux"):
            self.assertTrue(plat.candidate_paths("ffprobe", os_name))


class BinaryDiscoveryTests(EnvironmentCase):
    def test_windows_discovery_uses_path_then_package_candidates(self):
        self.set_env(DEMOCUT_FFMPEG=None, DEMOCUT_FAKE_OS="win32")
        from democut import ffmpeg

        binary = r"C:\Users\Élodie\démo d'été\ffmpeg.exe"
        with mock.patch.object(plat.shutil, "which", return_value=binary) as which:
            self.assertEqual(ffmpeg.find_ffmpeg(), binary)
            which.assert_called_once_with("ffmpeg.exe")
        with mock.patch.object(plat.shutil, "which", return_value=None), \
                mock.patch.object(plat, "candidate_paths", return_value=[binary]), \
                mock.patch.object(Path, "is_file", return_value=True), \
                mock.patch.object(plat.os, "access", return_value=True):
            self.assertEqual(ffmpeg.find_ffmpeg(), binary)

    def test_env_override_wins(self):
        fake = Path(self.tmp) / "my ffmpeg.exe"
        fake.write_text("#!/bin/sh\n", encoding="utf-8")
        fake.chmod(0o755)
        self.set_env(DEMOCUT_FFMPEG=str(fake))
        from democut import ffmpeg

        self.assertEqual(ffmpeg.find_ffmpeg(), str(fake))

    def test_a_wrong_override_does_not_fall_back(self):
        # Silently using a different binary than the one asked for would make
        # a render unreproducible.
        self.set_env(DEMOCUT_FFMPEG=str(Path(self.tmp) / "nope"))
        from democut import ffmpeg

        self.assertIsNone(ffmpeg.find_ffmpeg())

    def test_missing_binary_returns_none(self):
        self.assertIsNone(plat.find_binary("definitely-not-a-real-binary-xyz"))


class TextIoTests(EnvironmentCase):
    def test_write_text_is_utf8_and_atomic(self):
        target = Path(self.tmp) / "accents.txt"
        plat.write_text(target, "démo d'été — ça va\n")
        self.assertEqual(target.read_bytes().decode("utf-8"), "démo d'été — ça va\n")
        self.assertEqual(plat.read_text(target), "démo d'été — ça va\n")
        self.assertEqual(os.listdir(self.tmp), ["accents.txt"])

    def test_write_text_does_not_translate_newlines(self):
        target = Path(self.tmp) / "lf.txt"
        plat.write_text(target, "a\nb\n")
        self.assertEqual(target.read_bytes(), b"a\nb\n")

    def test_write_text_can_emit_crlf_with_a_bom(self):
        # Windows PowerShell 5.1 needs a BOM to read a script as UTF-8.
        target = Path(self.tmp) / "script.ps1"
        plat.write_text(target, "param()\n", newline="\r\n", bom=True)
        raw = target.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", raw)

    def test_two_renders_can_write_the_same_file_at_once(self):
        target, failures = Path(self.path("shared.txt")), []

        def write():
            try:
                for _ in range(60):
                    plat.write_text(target, "same\n")
            except OSError as error:
                failures.append(error)
        threads = [threading.Thread(target=write) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failures, [])
        self.assertEqual(os.listdir(str(target.parent)), ["shared.txt"])
        with mock.patch.object(plat.os, "getpid", return_value=-1):
            elsewhere = plat.beside(target)
        self.assertNotEqual(elsewhere, plat.beside(target))

    def test_write_text_replaces_an_existing_file(self):
        target = Path(self.tmp) / "x.txt"
        plat.write_text(target, "first")
        plat.write_text(target, "second")
        self.assertEqual(plat.read_text(target), "second")

    def test_command_line_is_display_only_but_readable(self):
        rendered = plat.command_line(["ffmpeg", "-i", "/tmp/a b.mp4"])
        self.assertEqual(rendered, 'ffmpeg -i "/tmp/a b.mp4"')


class DescribeTests(unittest.TestCase):
    def test_describe_reports_the_essentials(self):
        described = plat.describe()
        for key in ("os", "python", "executable", "cwd", "filesystem_encoding"):
            self.assertIn(key, described)


if __name__ == "__main__":
    unittest.main()
