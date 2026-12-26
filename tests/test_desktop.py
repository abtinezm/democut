"""The application: its icon on three systems, its one server, and how it ends."""

from __future__ import annotations

import io
import json
import os
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from democut import __version__, desktop, server
from democut import platform_support as plat

PAGE = "http://127.0.0.1:4777/#ticket=abc"


class _Folder(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="democut app ")).resolve()
        self.addCleanup(shutil.rmtree, str(self.folder), True)


class WindowTest(_Folder):
    def test_a_mac_opens_chrome_as_an_application(self):
        (self.folder / "Google Chrome.app").mkdir()
        command = desktop.window_command(PAGE, plat.MACOS, [self.folder])
        self.assertEqual(command, ["open", "-n", "-a", str(self.folder / "Google Chrome.app"),
                                   "--args", "--app=" + PAGE])

    def test_a_mac_without_one_uses_safari(self):
        self.assertEqual(desktop.window_command(PAGE, plat.MACOS, [self.folder]),
                         ["open", "-a", "Safari", PAGE])

    def test_windows_finds_edge_which_is_always_there(self):
        edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
        with mock.patch.object(plat, "_expand", lambda path: path.replace(
                "%ProgramFiles(x86)%", r"C:\Program Files (x86)")), \
                mock.patch.object(desktop.Path, "is_file", lambda path: str(path) == edge):
            self.assertEqual(desktop.window_command(PAGE, plat.WINDOWS), [edge, "--app=" + PAGE])

    def test_linux_without_a_known_browser_uses_the_default_one(self):
        with mock.patch.object(desktop.shutil, "which", return_value=None), \
                mock.patch.object(desktop.plat, "current_os", return_value=plat.LINUX), \
                mock.patch.object(desktop.webbrowser, "open") as opened:
            desktop.show(PAGE)
        opened.assert_called_once_with(PAGE)


@unittest.skipUnless(sys.platform == "darwin", "sips, iconutil and codesign are macOS tools")
class MacBundleTest(_Folder):
    def test_the_bundle_is_a_whole_application(self):
        bundle = desktop.install(self.folder, projects=self.folder / "my videos")
        self.assertEqual(bundle, self.folder / "DemoCut.app")
        with open(str(bundle / "Contents" / "Info.plist"), "rb") as stream:
            info = plistlib.load(stream)
        self.assertEqual((info["CFBundleExecutable"], info["CFBundleShortVersionString"]),
                         ("DemoCut", __version__))
        # Without them, a Mac that never had Rosetta refuses to open a bundle around a script.
        self.assertEqual(info["LSArchitecturePriority"][0], "arm64")
        self.assertTrue(info["LSRequiresNativeExecution"])
        launcher = bundle / "Contents" / "MacOS" / info["CFBundleExecutable"]
        self.assertTrue(launcher.stat().st_mode & stat.S_IXUSR)
        self.assertEqual(subprocess.run(["sh", "-n", str(launcher)]).returncode, 0)
        told = launcher.read_text(encoding="utf-8")
        self.assertIn("app open --projects '%s'" % (self.folder / "my videos"), told)
        self.assertIn(desktop.SYSTEM_PYTHON, told)
        icon = (bundle / "Contents" / "Resources" / "DemoCut.icns").read_bytes()
        self.assertEqual(icon[:4], b"icns")
        self.assertEqual(struct.unpack(">I", icon[4:8])[0], len(icon))
        self.assertEqual([path.name for path in self.folder.iterdir()], ["DemoCut.app"])
        self.assertEqual(subprocess.run(["codesign", "--verify", str(bundle)],
                                        stderr=subprocess.DEVNULL).returncode, 0)

    def test_a_failed_signature_is_told_and_what_to_do_with_it(self):
        from democut import cli

        real = desktop._runs_quietly
        with mock.patch.object(desktop, "_runs_quietly", lambda command: (
                command[0] != "codesign" and real(command))), \
                mock.patch("builtins.print") as told:
            self.assertEqual(cli.main(["app", "install", "--folder", str(self.folder)]), 0)
        self.assertIn("could not sign", " ".join(str(call.args[0]) for call in told.mock_calls))
        with mock.patch("builtins.print") as told:
            cli.main(["app", "install", "--folder", str(self.folder)])
        self.assertNotIn("could not sign", " ".join(str(call.args[0]) for call in told.mock_calls))

    def test_failed_icon_generation_preserves_the_installed_bundle(self):
        bundle = self.folder / "DemoCut.app"
        (bundle / "Contents").mkdir(parents=True)
        with (bundle / "Contents" / "Info.plist").open("wb") as stream:
            plistlib.dump(desktop.info_plist(), stream)
        marker = bundle / "previous"
        marker.write_text("keep", encoding="utf-8")
        with mock.patch.object(desktop, "make_icns", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "icon"):
                desktop.install(self.folder)
        self.assertTrue(marker.exists())

    def test_installing_twice_replaces_and_uninstalling_removes_only_ours(self):
        desktop.install(self.folder)
        desktop.install(self.folder)
        (self.folder / "Other.app").mkdir()
        self.assertEqual(desktop.uninstall(self.folder), [self.folder / "DemoCut.app"])
        self.assertEqual([path.name for path in self.folder.iterdir()], ["Other.app"])
        self.assertEqual(desktop.uninstall(self.folder), [])

    def test_an_application_of_somebody_else_is_left_alone(self):
        (self.folder / "DemoCut.app" / "Contents").mkdir(parents=True)
        with self.assertRaises(RuntimeError):
            desktop.install(self.folder)
        self.assertEqual(desktop.uninstall(self.folder), [])
        self.assertTrue((self.folder / "DemoCut.app").is_dir())


class PermissionTest(unittest.TestCase):
    def test_the_folders_macos_guards_are_announced(self):
        home = Path("/Users/élodie")
        for place, asked in (("Documents/democut", True), ("Desktop", True), ("Downloads/a/b", True),
                             ("democut", False), ("Documents-2/democut", False)):
            self.assertEqual(desktop.guarded(home / place, home, plat.MACOS), asked, place)
        self.assertFalse(desktop.guarded(home / "Documents", home, plat.WINDOWS))


class LauncherTest(_Folder):
    """The shell script of the bundle, with programs of the test in place of the real ones."""

    @unittest.skipIf(os.name == "nt", "a POSIX shell")
    def test_it_takes_the_first_python_that_works(self):
        code = self.folder / "Élodie's \"code\" $(touch INJECTED); &"
        plat.write_text(code / "democut" / "desktop.py", "")
        python = self.folder / "it's python"
        plat.write_text(python, "#!/bin/sh\n[ \"$1\" = -c ] || echo \"$PWD|$*\"\n")
        python.chmod(0o755)
        for chosen in (str(python), str(self.folder / "gone")):
            script = self.folder / "launcher"
            text = desktop.launcher_text(chosen, code).replace(
                desktop.SYSTEM_PYTHON, "'%s'" % str(python).replace("'", "'\\''"))
            plat.write_text(script, text)
            done = subprocess.run(["sh", str(script)], stdout=subprocess.PIPE, timeout=20)
            self.assertEqual(done.stdout.decode().strip(), "%s|-m democut app open" % code)

    def test_the_python_of_apple_is_named_once(self):
        told = desktop.launcher_text(desktop.SYSTEM_PYTHON)
        self.assertIn("for python in /usr/bin/python3; do", told)


class WindowsTest(_Folder):
    def install(self, powershell):
        with mock.patch.object(desktop.plat, "current_os", return_value=plat.WINDOWS), \
                mock.patch.dict(os.environ, {"DEMOCUT_HOME": str(self.folder / "home")}), \
                mock.patch.object(desktop.subprocess, "run", powershell):
            return desktop.install(self.folder, r"C:\Python 3.12\python.exe", None)

    def test_the_shortcut_gets_its_values_from_the_environment(self):
        seen = {}

        def powershell(command, **options):
            seen.update(options["env"], script=command[-1], name=command[0])
            Path(options["env"]["DEMOCUT_LNK"]).write_bytes(
                b"L\x00" + options["env"]["DEMOCUT_ARGUMENTS"].encode("utf-16-le"))
        self.assertEqual(self.install(powershell), self.folder / "DemoCut.lnk")
        self.assertEqual(self.install(powershell), self.folder / "DemoCut.lnk")
        self.assertEqual(seen["name"], "powershell")
        self.assertNotIn("Python 3.12", seen["script"])
        self.assertEqual(seen["DEMOCUT_ARGUMENTS"], "-m democut app open")
        icon = Path(seen["DEMOCUT_ICON"]).read_bytes()
        self.assertEqual(icon[:6], b"\x00\x00\x01\x00\x01\x00")
        self.assertEqual(icon[22:26], b"\x89PNG")
        with mock.patch.object(desktop.plat, "current_os", return_value=plat.WINDOWS):
            self.assertEqual(desktop.uninstall(self.folder), [self.folder / "DemoCut.lnk"])

    def test_a_shortcut_of_somebody_else_is_neither_replaced_nor_removed(self):
        def powershell(_, **options):
            raise AssertionError("nothing may be written")
        for name in ("DemoCut.lnk", "DemoCut.cmd"):
            other = self.folder / name
            other.write_bytes("C:\\other\\democut.exe".encode("utf-16-le"))
            with self.assertRaisesRegex(RuntimeError, "something else"):
                self.install(powershell)
            with mock.patch.object(desktop.plat, "current_os", return_value=plat.WINDOWS):
                self.assertEqual(desktop.uninstall(self.folder), [])
            other.unlink()

    def test_without_powershell_a_batch_file_does_it(self):
        def forbidden(*_, **__):
            raise OSError("blocked")
        made = self.install(forbidden)
        self.assertEqual(made.name, "DemoCut.cmd")
        told = made.read_bytes().decode("utf-8")
        self.assertIn('"C:\\Python 3.12\\python.exe" "-m" "democut" "app" "open"\r\n', told)
        with mock.patch.object(desktop.plat, "current_os", return_value=plat.WINDOWS):
            self.assertEqual(desktop.uninstall(self.folder), [made])

    def test_batch_quotes_metacharacters_and_disables_delayed_expansion(self):
        told = desktop.command_file(r"C:\Py&Co\python.exe", Path("C:/Élodie's & demo"),
                                    "C:\\takes!%PATH%&more\\")
        self.assertIn("setlocal DisableDelayedExpansion", told)
        self.assertIn('"C:\\Py&Co\\python.exe"', told)
        self.assertIn('"C:\\takes!%%PATH%%&more\\\\"', told)
        self.assertNotIn('start ""', told)
        for bad in ('x"&calc&"', "x\ncalc", "x\rcalc"):
            with self.assertRaises(ValueError):
                desktop.command_file(bad, Path("C:/demo"), None)

    def test_pythonw_is_used_when_it_is_there(self):
        with mock.patch.object(desktop.Path, "is_file", return_value=True):
            self.assertEqual(desktop.windowless(r"C:\Py\python.exe"), r"C:\Py\pythonw.exe")
        self.assertEqual(desktop.windowless(r"C:\Py\python.exe"), r"C:\Py\python.exe")


class LinuxTest(_Folder):
    def test_desktop_values_cannot_inject_another_key(self):
        told = desktop.desktop_entry("/bin/python3", Path("/tmp/a\nExec=bad\t\\name"), "/tmp/a\nName=bad")
        self.assertEqual(sum(line.startswith("Exec=") for line in told.splitlines()), 1)
        self.assertIn(r"Path=/tmp/a\nExec=bad\t\\name", told)
        self.assertIn(r'"/tmp/a\nName=bad"', told)

    def test_the_entry_is_quoted_and_only_ours_is_removed(self):
        with mock.patch.object(desktop.plat, "current_os", return_value=plat.LINUX):
            made = desktop.install(self.folder, "/opt/my python/bin/python3", None)
            told = made.read_text(encoding="utf-8")
            self.assertIn('Exec="/opt/my python/bin/python3" "-m" "democut" "app" "open"\n', told)
            self.assertIn("Terminal=false", told)
            self.assertEqual(desktop.uninstall(self.folder), [made])
            plat.write_text(made, "[Desktop Entry]\nName=DemoCut\n")
            self.assertEqual(desktop.uninstall(self.folder), [])
        self.assertEqual(desktop._desktop_quote("a$b%c"), '"a\\\\$b%%c"')


class LifeTest(_Folder):
    """One real server per test, with a patience of a fraction of a second."""

    def start(self, grace=0.4, first=8.0):
        self.output = io.StringIO()

        def work():
            with redirect_stdout(self.output):
                desktop.serve(self.folder, 0, grace, first)
        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        limit = time.monotonic() + 10
        while desktop.running(self.folder) is None:
            self.assertLess(time.monotonic(), limit)
            time.sleep(0.02)
        self.port = desktop.running(self.folder)

    def ended(self, seconds):
        self.thread.join(seconds)
        return not self.thread.is_alive()

    def window(self):
        return urllib.request.urlopen("http://127.0.0.1:%d/api/events?token=%s" % (
            self.port, server.saved_token(self.folder)), timeout=10)

    def test_it_ends_after_its_last_window_and_leaves_nothing(self):
        self.start()
        first, second = self.window(), self.window()
        first.readline()
        second.readline()
        first.close()
        self.assertFalse(self.ended(1.5))
        second.close()
        self.assertTrue(self.ended(8))
        self.assertFalse((self.folder / desktop.STATE).exists())
        self.assertNotIn(server.saved_token(self.folder), self.output.getvalue())

    def test_a_render_is_waited_for(self):
        with mock.patch("democut.operations.App.busy", return_value=True):
            self.start(first=0.2)
            self.assertFalse(self.ended(1.2))
        self.assertTrue(self.ended(8))

    def test_a_second_launch_finds_the_first(self):
        self.start()

        def never(root):
            raise AssertionError("a second server was started")
        page = desktop.address(self.folder, never)
        self.assertTrue(page.startswith("http://127.0.0.1:%d/#ticket=" % self.port))
        self.assertNotIn(server.saved_token(self.folder), page)
        ticket = page.partition("=")[2]
        self.assertEqual(self.enter(ticket), {"token": server.saved_token(self.folder)})
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.enter(ticket)
        self.assertEqual(refused.exception.code, 401)
        refused.exception.close()

    def enter(self, ticket):
        request = urllib.request.Request(
            "http://127.0.0.1:%d/api/enter" % self.port, json.dumps({"ticket": ticket}).encode(),
            {"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=10) as reply:
            return json.loads(reply.read().decode())

    def test_token_creation_is_inside_the_launcher_lock(self):
        original = server.saved_token
        def checked(root):
            self.assertTrue((root / desktop.LOCK).exists())
            return original(root)
        with mock.patch.object(server, "saved_token", side_effect=checked):
            with self.assertRaises(RuntimeError):
                desktop.address(self.folder, lambda root: mock.Mock(poll=lambda: 1))

    def test_startup_lock_cannot_expire_before_startup_timeout(self):
        self.assertGreater(desktop._LaunchLock.STALE, desktop.STARTS_IN)
        self.assertGreater(desktop._LaunchLock.PATIENCE, desktop.STARTS_IN)

    def test_what_a_crash_left_does_not_fool_the_launcher(self):
        plat.write_text(self.folder / desktop.STATE, json.dumps({"port": 1, "pid": 1}))
        self.assertIsNone(desktop.running(self.folder))
        plat.write_text(self.folder / desktop.STATE, "[]")
        self.assertIsNone(desktop.running(self.folder))

    def test_a_server_that_dies_at_once_says_why(self):
        def dies(root):
            plat.write_text(root / desktop.LOG, "no module named democut\n")
            return mock.Mock(poll=lambda: 1)
        with self.assertRaises(RuntimeError) as told:
            desktop.address(self.folder, dies)
        self.assertIn("no module named democut", str(told.exception))


if __name__ == "__main__":
    unittest.main()
