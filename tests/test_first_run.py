"""A computer where something is missing, the example, and installing a voice."""

from __future__ import annotations

import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from democut import activity, ffmpeg, first_run, studio_api
from democut import platform_support as plat
from democut.project import ProjectError
from tests.helpers import requires_ffmpeg
from tests.test_studio import _Studio

ABLE = {name: True for name in first_run.NEEDED}


def until(check, seconds=10.0):
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        if check():
            return True
        time.sleep(0.02)
    return False


class CommandTest(unittest.TestCase):
    """What to paste, on systems this test does not run on."""

    def test_a_mac_with_homebrew_gets_the_ffmpeg_that_can_draw_words(self):
        with mock.patch.object(first_run, "_brew", return_value="/opt/homebrew/bin/brew"):
            self.assertEqual(first_run.install_command("ffmpeg", plat.MACOS),
                             "brew install ffmpeg-full")

    def test_a_new_mac_gets_homebrew_in_the_same_line(self):
        with mock.patch.object(first_run, "_brew", return_value=None):
            arm = first_run.install_command("ffmpeg", plat.MACOS, "arm64")
            intel = first_run.install_command("ffmpeg", plat.MACOS, "x86_64")
        self.assertTrue(arm.startswith("/bin/bash -c") and arm.endswith(
            " && /opt/homebrew/bin/brew install ffmpeg-full"), arm)
        self.assertIn(" && /usr/local/bin/brew install", intel)
        self.assertNotIn("\n", arm)

    def test_windows_and_linux_use_their_own(self):
        self.assertEqual(first_run.install_command("ffmpeg", plat.WINDOWS),
                         "winget install --exact --id Gyan.FFmpeg")
        with mock.patch.object(first_run.shutil, "which",
                               lambda name: "/usr/bin/dnf" if name == "dnf" else None):
            self.assertEqual(first_run.install_command("ffmpeg", plat.LINUX),
                             "sudo dnf install -y ffmpeg")

    def test_a_folder_with_a_space_is_quoted(self):
        self.assertEqual(first_run.modules_command(Path("/Users/x/My Apps/motion"), plat.MACOS),
                         "npm install --prefix '/Users/x/My Apps/motion'")
        self.assertEqual(first_run.modules_command(Path.home() / "democut" / "motion", plat.MACOS),
                         "npm install --prefix ~/democut/motion")
        self.assertIn('--prefix "', first_run.modules_command(Path("motion"), plat.WINDOWS))

    def test_the_complete_ffmpeg_of_homebrew_wins_over_the_path(self):
        keg = "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg"
        with mock.patch.object(plat.os.path, "isfile", lambda path: path == keg), \
                mock.patch.object(plat.os, "access", return_value=True):
            self.assertEqual(plat.find_binary("ffmpeg", None, plat.MACOS), keg)


class SetupTest(_Studio):
    def test_no_ffmpeg_is_said_with_its_command(self):
        with mock.patch.object(ffmpeg, "find_ffmpeg", return_value=None):
            told = self.studio("setup")
        self.assertFalse(told["ready"])
        self.assertEqual(told["ffmpeg"]["state"], "missing")
        self.assertIn("ffmpeg", told["ffmpeg"]["command"].lower())

    def test_an_ffmpeg_without_words_is_only_half_of_one(self):
        with mock.patch.object(ffmpeg, "find_ffmpeg", return_value="/usr/local/bin/ffmpeg"), \
                mock.patch.object(ffmpeg, "capabilities", return_value=dict(ABLE, ass=False)):
            told = self.studio("setup")
        self.assertEqual((told["ffmpeg"]["state"], told["ffmpeg"]["lacks"], told["ready"]),
                         ("partial", ["ass"], False))

    def test_no_node_is_not_a_reason_to_stop(self):
        with mock.patch.object(ffmpeg, "find_ffmpeg", return_value="/usr/local/bin/ffmpeg"), \
                mock.patch.object(ffmpeg, "capabilities", return_value=ABLE), \
                mock.patch.object(first_run.node, "describe", return_value={
                    "available": False, "node": None, "npx": None, "reason": "Node.js not found"}):
            told = self.studio("setup")
        self.assertTrue(told["ready"])
        self.assertEqual(told["motion"]["state"], "missing")
        self.assertIn("npm install --prefix", told["motion"]["command"])

    def test_a_python_too_old_for_the_voice_gets_the_command_of_a_newer_one(self):
        with mock.patch.object(first_run.venvs, "python_for", return_value=None), \
                mock.patch.object(first_run.venvs, "python_candidates", return_value=[]):
            told = self.studio("setup")["voice"]
        self.assertFalse(told["installable"])
        self.assertIn("ython", told["command"])


class InstallerTest(unittest.TestCase):
    def run_one(self, install, warm_up=lambda *_: ["giovanni"]):
        installer = first_run.Installer(install, warm_up)
        installer.start()
        self.assertTrue(until(lambda: not installer.busy()))
        return installer.view()

    def test_it_says_each_step_and_ends(self):
        steps, installer = [], None

        def install(name, say):
            steps.append(installer.view()["step"])
            say("installing pocket-tts in it")
            steps.append(installer.view()["step"])

        def warm_up(name, room, language):
            steps.append(installer.view()["step"])
            self.assertTrue(Path(room).is_dir())
            self.assertEqual((name, language), ("pocket", "en"))

        installer = first_run.Installer(install, warm_up)
        installer.start(language="en")
        self.assertTrue(until(lambda: not installer.busy()))
        self.assertEqual(steps, list(first_run.Installer.STEPS))
        self.assertEqual(installer.view()["state"], "done")

    def test_a_failure_is_told_not_thrown(self):
        def install(name, say):
            raise first_run.venvs.VenvError("pocket needs Python 3.10")
        seen = self.run_one(install)
        self.assertEqual(seen["state"], "failed")
        self.assertIn("3.10", seen["error"])

    def test_it_can_be_stopped_and_started_again(self):
        began = threading.Event()

        def install(name, say):
            began.set()
            for _ in range(500):
                activity.current().check()
                time.sleep(0.01)
        installer = first_run.Installer(install, lambda *_: [])
        installer.start()
        self.assertTrue(began.wait(5))
        installer.start()           # a second click is the same installation
        self.assertEqual(installer.cancel()["state"], "cancelled")
        self.assertEqual(installer.start()["state"], "running")
        installer.cancel()


class ExampleTest(_Studio):
    @requires_ffmpeg
    def test_one_click_gives_a_project_with_a_plan_and_always_the_same(self):
        for language, words in (("fr", "invisible"), ("en", "Your CLI")):
            made = self.studio("example", language=language)
            self.assertEqual(self.studio("example", language=language),
                             {"project": made["project"], "made": False})
            project = self.app.store.open(made["project"])
            plan = project.plan()
            self.assertEqual((plan["language"], len(plan["scenes"])), (language, 5))
            self.assertIn(words, plan["scenes"][0]["headline"])

    @requires_ffmpeg
    def test_an_example_that_was_deleted_is_made_again(self):
        made = self.studio("example", language="en")["project"]
        (self.app.store.root / made / "project.json").unlink()
        self.assertTrue(self.studio("example", language="en")["made"])

    def test_both_languages_show_the_same_evidence(self):
        import json
        plans = [json.loads((studio_api.EXAMPLE / name).read_text(encoding="utf-8"))
                 for name in ("edit-plan.json", "edit-plan.en.json")]
        french, english = [[(item["id"], item["type"], item.get("lines"), item["evidence"])
                            for item in plan["scenes"]] for plan in plans]
        self.assertEqual(french, english)
        proof = (studio_api.EXAMPLE / "cli-evidence.txt").read_text(encoding="utf-8")
        for scene in plans[1]["scenes"]:
            for line in scene.get("lines") or []:
                self.assertIn(line["text"], proof)

    def test_it_asks_for_a_language_it_has(self):
        self.refused("example", language="de")


if __name__ == "__main__":
    unittest.main()
