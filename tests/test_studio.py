"""What the Studio's page stands on: its own questions, the AI bridge, its files."""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from democut import (bridge, lengths, node, ocr, operations, server, storyboard, studio_api,
                     style, writer)
from democut import platform_support as plat
from democut.project import ProjectError
from tests.helpers import make_clip, make_image, make_voice_file, requires_ffmpeg
from tests.test_server import _Case

README = ("# Box\n\nBox packs a folder in one command.\n\n```\npip install box\nbox pack .\n```\n\n"
          "It keeps every file and says what it did.\n")

# What a model answers with, played by a program the bridge starts like the real one.
PRETENDER = '''import json, os, sys
heard = sys.stdin.buffer.read().decode("utf-8")
here = os.path.dirname(os.path.abspath(__file__))
calls = os.path.join(here, "calls.jsonl")
with open(calls, "a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "heard": heard, "cwd": os.listdir("."),
                          "nested": "CLAUDECODE" in os.environ}) + "\\n")
turn = len(open(calls, encoding="utf-8").read().splitlines())
replies = json.load(open(os.path.join(here, "replies.json"), encoding="utf-8"))
reply = replies[min(turn, len(replies)) - 1]
if "-o" in sys.argv:
    with open(sys.argv[sys.argv.index("-o") + 1], "w", encoding="utf-8") as out:
        out.write(reply)
else:
    print(json.dumps({"type": "system"}))
    print(json.dumps({"type": "result", "is_error": reply.startswith("!"),
                      "result": reply.lstrip("!")}))
'''


class Pretender(object):
    """A ``claude`` or ``codex`` that answers what the test decided."""

    def __init__(self, folder: Path, *replies: str):
        self.folder = folder
        folder.mkdir()
        plat.write_text(folder / "ai.py", PRETENDER)
        plat.write_text(folder / "replies.json", json.dumps(replies))
        self.program = folder / ("ai.cmd" if os.name == "nt" else "ai")
        plat.write_text(self.program, "@\"%s\" \"%s\" %%*\r\n" % (
            sys.executable, folder / "ai.py") if os.name == "nt" else
            "#!/bin/sh\nexec \"%s\" \"%s\" \"$@\"\n" % (sys.executable, folder / "ai.py"))
        self.program.chmod(self.program.stat().st_mode | stat.S_IXUSR)

    def calls(self):
        lines = (self.folder / "calls.jsonl").read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines]


class _Studio(_Case):
    def studio(self, name, /, **given):
        status, data = self.ask("POST", "/api/studio/" + name, given)
        self.assertEqual(status, 200, data)
        return data

    def refused(self, name, /, **given):
        status, data = self.ask("POST", "/api/studio/" + name, given)
        self.assertGreaterEqual(status, 400, data)
        return data["error"]

    def upload(self, project, path):
        status, data = self.ask("POST", "/api/projects/%s/upload?name=%s" % (project, path.name),
                                path.read_bytes(), {"Content-Type": "application/octet-stream"})
        self.assertEqual(status, 200, data)
        return data

    def written(self, project):
        """A project with a README and its first plan."""
        self.do("add_inputs", project=project, text=README, text_name="README.md")
        self.do("draft_plan", project=project, narration="none")
        return self.do("get_plan", project=project)["plan"]


class TheStaticPage(_Studio):
    def get(self, path, headers=None):
        return self.ask("GET", path, headers=headers, token=False)

    def test_everything_the_offline_shell_keeps_is_served(self):
        worker = (server.STATIC / "sw.js").read_text(encoding="utf-8")
        shell = re.findall(r"'(/[^']*)'", worker.split("const SHELL", 1)[1].split("];")[0])
        self.assertGreater(len(shell), 15)
        for path in shell:
            self.assertEqual(self.get(path)[0], 200, path)
        page = (server.STATIC / "index.html").read_text(encoding="utf-8")
        for script in server.STATIC.glob("*.js"):
            if script.name != "sw.js":
                self.assertIn("/" + script.name, shell)
        for path in re.findall(r'(?:src|href)="(/[^"]+)"', page):
            self.assertEqual(self.get(path)[0], 200, path)

    def test_it_can_be_installed(self):
        status, manifest = self.get("/manifest.webmanifest")
        manifest = json.loads(manifest.decode("utf-8"))
        self.assertEqual(status, 200)
        self.assertEqual(self.headers["content-type"], "application/manifest+json")
        self.assertEqual(manifest["display"], "standalone")
        self.assertLessEqual({"192x192", "512x512"}, {item["sizes"] for item in manifest["icons"]})
        for icon in manifest["icons"]:
            self.assertEqual(self.get(icon["src"])[0], 200, icon)

    def test_nothing_is_loaded_from_elsewhere(self):
        for path in server.STATIC.iterdir():
            if path.suffix in (".html", ".js", ".css", ".webmanifest"):
                said = path.read_text(encoding="utf-8")
                for link in re.findall(r"""(?:src|href|url|import|from|fetch)\W{1,3}(https?://[^"') ]+)""",
                                       said):
                    self.fail("%s loads %s" % (path.name, link))

    def test_the_board_counts_a_cut_as_the_engine_does(self):
        page = (server.STATIC / "app.js").read_text(encoding="utf-8")
        across, fps = re.search(r"const CUT = (\d+) / (\d+);", page).groups()
        self.assertAlmostEqual(int(across) / int(fps), lengths.CUT)

    def test_a_showcase_clip_is_streamed_in_parts(self):
        clip = (server.STATIC / "show" / "cli.mp4").read_bytes()
        status, data = self.get("/show/cli.mp4", {"Range": "bytes=10-19"})
        self.assertEqual((status, data), (206, clip[10:20]))
        self.assertEqual(self.headers["content-range"], "bytes 10-19/%d" % len(clip))

    def test_no_way_out_of_the_page_folder(self):
        for path in ("/fonts/../../server.py", "/../server.py", "/.hidden", "/show", "/fonts",
                     "/c:/windows"):
            self.assertEqual(self.get(path)[0], 404, path)


class TheQuestions(_Studio):
    def test_they_need_the_token_and_the_right_shape(self):
        self.assertEqual(self.ask("POST", "/api/studio/about", {}, token=False)[0], 401)
        self.assertEqual(self.ask("GET", "/api/studio/about")[0], 405)
        self.assertEqual(self.ask("POST", "/api/studio/nothing", {})[0], 404)
        self.assertEqual(self.refused("look", project="nope")["code"], "invalid")

    def test_about_says_nothing_private(self):
        about = self.studio("about")
        self.assertEqual(about["ai"], "off")
        self.assertNotIn(str(Path.home()), json.dumps(about))
        self.assertIn("accent", json.dumps(about["catalogue"]))

    def test_a_look_is_saved_replaced_and_forgotten(self):
        self.studio("save_look", name="Rouge  maison", style={"accent": "flash"})
        kept = self.studio("save_look", name="Rouge maison", style={"accent": "orange"})
        self.assertEqual([(item["name"], item["style"]["accent"]) for item in kept["looks"]],
                         [("Rouge maison", "orange")])
        self.assertEqual(self.studio("forget_look", name="Rouge maison")["looks"], [])
        self.assertEqual(self.refused("save_look", name="x", style={"accent": "zzz"})["code"],
                         "invalid")

    def test_settings_written_by_hand_are_checked(self):
        plat.write_text(self.app.store.root / studio_api.SETTINGS, json.dumps(
            {"ai": "rm -rf", "looks": [{"name": "ok", "style": {"base": "paper"}},
                                       {"name": "bad", "style": {"base": "beige"}}, 3]}))
        about = self.studio("about")
        self.assertEqual((about["ai"], [item["name"] for item in about["looks"]]), ("off", ["ok"]))

    def test_an_accent_that_moves_is_told(self):
        project = self.project()
        done = self.do("set_style", project=project, style={"accent": "#E03131"})
        self.assertTrue(any("to stay legible in the look riso-zine" in note
                            for note in done["notes"]), done)
        done = self.do("set_style", project=project,
                       style={"look": "salle-de-montage", "accent": "#E03131"})
        self.assertTrue(any("pour rester lisible" in note for note in done["notes"]), done)
        self.assertEqual(self.do("set_style", project=project, style={"accent": "volt"})["notes"],
                         [])
        # The accent stays, the base makes it change.
        paper = self.do("set_style", project=project, style={"base": "paper"})
        self.assertEqual(paper["notes"], style.accent_notices("volt", "paper"))

    def test_the_folder_is_opened_by_the_system(self):
        project = self.project()
        with mock.patch.object(plat, "open_folder") as opened:
            told = self.studio("reveal", project=project)
        self.assertEqual(opened.call_args[0][0], self.app.store.open(project).folder)
        self.assertNotIn(str(Path.home()), told["folder"])
        self.assertEqual(plat.folder_command("/a b", plat.MACOS), ["open", "/a b"])
        self.assertEqual(plat.folder_command("/a b", plat.LINUX), ["xdg-open", "/a b"])

    def test_a_readme_is_understood(self):
        project = self.project()
        added = self.do("add_inputs", project=project,
                        text=README, text_name="README.md")["added"][0]
        told = self.studio("look", project=project, input=added["id"])
        self.assertEqual((told["title"], told["commands"][0]), ("Box", "pip install box"))
        self.assertEqual(told["excerpt"][0], "# Box")

    def test_the_teleprompter_and_the_voices(self):
        project = self.project()
        self.assertEqual(self.refused("script", project=project)["code"], "not_found")
        plan = self.written(project)
        script = self.studio("script", project=project)
        self.assertEqual([line["text"] for line in script["lines"]],
                         [scene["voice"] for scene in plan["scenes"] if scene.get("voice")])
        self.assertTrue(all(line["seconds"] > 0 for line in script["lines"]))
        voices = self.studio("voices", project=project)
        # A voice whose rights are personal is not even offered.
        self.assertEqual({item["engine"] for item in voices["engines"]}, {"pocket", "kyutai-mlx"})
        self.assertEqual(self.refused("voice_sample", project=project, engine="pocket",
                                      voice="nobody")["code"], "not_found")

    def test_a_sample_says_the_users_own_words(self):
        plan = {"language": "fr-FR", "scenes": [{"voice": "Range ton dossier en une commande."},
                                                {"voice": "Et rien ne se perd."},
                                                {"voice": "x" * 200}]}
        self.assertEqual(studio_api._line_to_say(plan, "fr"),
                         "Range ton dossier en une commande. Et rien ne se perd.")
        self.assertEqual(studio_api._line_to_say(plan, "en"), studio_api.SAMPLES["en"])
        self.assertEqual(studio_api._line_to_say(None, "de"), studio_api.SAMPLES["en"])


@requires_ffmpeg
class WhatIsInAFile(_Studio):
    def test_a_recording_becomes_a_filmstrip_with_its_scenes(self):
        from democut import ffmpeg
        cut = self.folder / "cut.mp4"
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "color=c=red:s=320x240:r=30:d=2", "-f", "lavfi", "-i",
                       "color=c=blue:s=320x240:r=30:d=2", "-filter_complex",
                       "[0][1]concat=n=2:v=1:a=0", "-pix_fmt", "yuv420p", str(cut)])
        project = self.project()
        record = self.upload(project, cut)["added"][0]
        with mock.patch.object(ocr, "reader", return_value=None):
            told = self.studio("look", project=project, input=record["id"])
        self.assertEqual(len(told["frames"]), studio_api.FRAMES)
        self.assertEqual(len(told["moments"]), 2)
        self.assertAlmostEqual(told["moments"][1], 2.0, delta=0.2)
        status, data = self.ask("GET", "/api/projects/%s/files/%s" % (
            project, told["frames"][0]["file"]))
        self.assertEqual((status, data[:2]), (200, b"\xff\xd8"))

        # The moment that matters, and what is refused as one.
        view = self.do("update_project", project=project,
                       highlight={"input": record["id"], "at": 2.5})
        self.assertEqual(view["highlight"], {"input": record["id"], "at": 2.5})
        status, data = self.ask("POST", "/api/update_project", {
            "project": project, "highlight": {"input": record["id"], "at": 40}})
        self.assertEqual((status, data["error"]["code"]), (400, "invalid"))
        self.do("remove_input", project=project, input=record["id"])
        self.assertIsNone(self.do("get_project", project=project)["highlight"])

    def test_a_sound_becomes_bars(self):
        project = self.project()
        record = self.upload(project, Path(make_voice_file(self.folder / "take.wav")))["added"][0]
        bars = self.studio("look", project=project, input=record["id"])["peaks"]
        self.assertEqual((len(bars), max(bars)), (studio_api.PEAKS, 1.0))

    def test_the_order_and_the_money_shot_decide_the_opening(self):
        project = self.project()
        ids = [self.upload(project, Path(make_image(self.folder / name)))["added"][0]["id"]
               for name in ("one.png", "two.png", "three.png")]
        view = self.do("update_project", project=project, order=[ids[2]], name="  Big   Box ",
                       goal="show it", language="en")
        self.assertEqual([item["id"] for item in view["inputs"]], [ids[2], ids[0], ids[1]])
        self.assertEqual((view["name"], view["goal"], view["language"]), ("Big Box", "show it", "en"))
        self.do("update_project", project=project, highlight={"input": ids[1], "at": None})
        self.do("draft_plan", project=project, narration="none")
        plan = self.do("get_plan", project=project)["plan"]
        self.assertIn(ids[1], json.dumps(plan["scenes"][0]))
        shown = self.studio("prompt", project=project, wish="plus court")
        self.assertIn("matters most, to show early and large: input %s" % ids[1], shown["prompt"])
        self.assertIn("plus court", shown["prompt"])
        self.assertEqual(len(shown["pictures"]), 3)

    def test_projects_have_a_cover_before_any_render(self):
        project = self.project()
        self.assertEqual(self.card(project)["state"], "empty")
        self.upload(project, Path(make_image(self.folder / "cover.png")))
        card = self.card(project)
        self.assertEqual((card["state"], card["inputs"]), ("inputs", 1))
        self.assertTrue((self.app.store.open(project).folder / card["cover"]).is_file())
        self.assertEqual(self.studio("outputs", project=project), {"outputs": []})

    def card(self, project):
        return next(item for item in self.studio("projects", limit=60)["projects"]
                    if item["id"] == project)


class TheOpenings(_Studio):
    def test_three_are_offered_and_one_is_swapped_in(self):
        project = self.project()
        self.assertEqual(self.refused("hooks", project=project)["code"], "not_found")
        before = self.written(project)
        self.studio("hooks", project=project)
        plan = self.do("get_plan", project=project)["plan"]
        self.assertEqual([item["id"] for item in plan["hook_variants"]],
                         ["hook-a", "hook-b", "hook-c"])
        self.do("pick_hook", project=project, hook="hook-b")
        after = self.do("get_plan", project=project)["plan"]
        self.assertEqual(after["scenes"][0]["id"], before["scenes"][0]["id"])
        self.assertEqual(after["scenes"][0]["voice"], plan["hook_variants"][1]["voice"])
        self.assertEqual(after["hook_variants"][1]["voice"], before["scenes"][0]["voice"])
        self.assertEqual(self.ask("POST", "/api/pick_hook", {"project": project, "hook": "z"})[0], 404)

    def test_a_new_draft_keeps_the_chosen_voice(self):
        project = self.project()
        plan = self.written(project)
        plan["voice"] = {"engine": "pocket", "name": "george", "speed": 1.15}
        self.do("set_plan", project=project, plan=plan)
        self.do("draft_plan", project=project, narration="none")
        self.assertEqual(self.do("get_plan", project=project)["plan"]["voice"], plan["voice"])


class TheAnswerOfAModel(_Studio):
    def test_one_word_carries_the_accent(self):
        for given, kept in (("*Le style*, à l'instant", "Le *style*, à l'instant"),
                            ("Un *mot* seul", "Un *mot* seul"), ("Rien", "Rien"),
                            ("*Un* et *deux*", "*Un* et deux"),
                            ("*a b* c *d*", "a *b* c d")):
            self.assertEqual(writer.one_accent(given), kept)

    def test_a_pasted_plan_is_saved_and_settles_the_comments(self):
        project = self.project()
        plan = self.written(project)
        comment = self.do("add_comment", project=project, text="plus court")["comment"]["id"]
        self.do("set_plan", project=project, plan=dict(plan, voice={"speed": 1.1}))
        plan["scenes"][0]["headline"] = "*La boîte* à outils"
        plan.pop("voice", None)
        reply = "Voici :\n```json\n%s\n```" % json.dumps(
            {"plan": plan, "resolves": [comment, "nope"], "summary": "Plus court."})
        done = self.studio("import", project=project, text=reply)
        self.assertEqual((done["resolved"], done["summary"]), ([comment], "Plus court."))
        saved = self.do("get_plan", project=project)["plan"]
        self.assertEqual(saved["scenes"][0]["headline"], "La *boîte* à outils")
        self.assertEqual(saved["voice"], {"speed": 1.1})        # not a word about it: kept

    def test_a_bad_answer_changes_nothing(self):
        project = self.project()
        plan = self.written(project)
        plan["scenes"][0]["type"] = "explosion"
        for text in ("hello", "{}", "{\"plan\": {\"scenes\": 3}}", json.dumps(plan),
                     json.dumps(dict(plan, hook_variants=4))):
            self.assertEqual(self.refused("import", project=project, text=text)["code"], "invalid")
        self.assertEqual(self.do("get_project", project=project)["revision"], 1)


class TheUsersOwnAI(_Studio):
    def setUp(self):
        self.room = Path(tempfile.mkdtemp(prefix="democut ai "))
        self.addCleanup(shutil.rmtree, str(self.room), True)

    def signed_in(self, name, *replies):
        ai = Pretender(self.room / name, *replies)
        patch = mock.patch.dict(os.environ, {"DEMOCUT_" + name.upper(): str(ai.program),
                                             "CLAUDECODE": "1"})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.studio, "settings", ai="off")
        self.studio("settings", ai=name)
        return ai

    def test_it_is_off_until_somebody_turns_it_on(self):
        project = self.project()
        with mock.patch.object(bridge, "ask") as asked:
            self.assertEqual(self.refused("ask", project=project)["code"], "unavailable")
        asked.assert_not_called()
        with mock.patch.dict(os.environ, {"DEMOCUT_CODEX": str(self.room / "none")}):
            self.refused("settings", ai="codex")

    def test_a_refused_plan_is_asked_again_with_what_was_wrong(self):
        project = self.project()
        plan = self.written(project)
        bad = json.loads(json.dumps(plan))
        bad["scenes"][0]["type"] = "explosion"
        plan["scenes"][0]["voice"] = "Regarde bien."
        ai = self.signed_in("claude", json.dumps({"plan": bad}),
                            json.dumps({"plan": plan, "summary": "Une autre entrée."}))
        done = self.studio("ask", project=project, wish="plus de punch; $(whoami)")
        self.assertEqual(done["summary"], "Une autre entrée.")
        first, second = ai.calls()
        self.assertIn("plus de punch", first["heard"])
        self.assertNotIn("whoami", " ".join(first["argv"]))     # never on a command line
        self.assertEqual((first["cwd"], first["nested"]), ([], False))
        self.assertEqual(first["argv"][first["argv"].index("--tools") + 1], "")
        self.assertIn("explosion", second["heard"])
        self.assertEqual(self.do("get_plan", project=project)["plan"]["scenes"][0]["voice"],
                         "Regarde bien.")

    def test_a_translation_is_asked_again_with_what_was_wrong(self):
        project = self.project()
        self.written(project)
        prompt = self.studio("translation", project=project, language="nl")["prompt"]
        lines = json.loads(prompt[prompt.index("\n{") + 1:prompt.rindex("}\n\nAnswer") + 1])
        words = {key: "Alles staat klaar in deze map." if key.endswith("voice") else
                 "Klaar om te gebruiken" for key in lines}
        words = {key: words[key] + "".join(" " + number for number in re.findall(
            r"\d+(?:[.,]\d+)*", lines[key])) for key in words}
        self.assertEqual(self.refused("translate", project=project,
                                      language="nl")["code"], "unavailable")
        ai = self.signed_in("claude", json.dumps({"words": {"scenes/none/voice": "x"}}),
                            json.dumps({"words": words}))
        made = self.studio("translate", project=project, language="nl")
        self.assertIn("scenes/none/voice", ai.calls()[1]["heard"])
        self.assertTrue(made["created"])
        family = self.studio("family", project=made["project"])["family"]
        self.assertEqual([item["project"] for item in family], [project, made["project"]])
        self.assertEqual([item["language"] for item in family][1], "nl")
        pasted = self.studio("translate", project=project, language="nl",
                             text="Here it is:\n```json\n%s\n```" % json.dumps({"words": words}))
        self.assertEqual((pasted["project"], pasted["created"]), (made["project"], False))

    def test_codex_answers_through_a_file(self):
        self.signed_in("codex", "a reply é")
        picture = self.room / "seen.jpg"
        picture.write_bytes(b"x")
        self.assertEqual(bridge.ask("codex", "hello", [picture]), "a reply é")
        line = bridge.command("codex", "codex", Path("a"), [picture])
        self.assertEqual(line[-1], "-")
        self.assertIn("read-only", line)

    def test_a_failure_says_why(self):
        self.signed_in("claude", "!Credit balance is too low")
        with self.assertRaisesRegex(bridge.BridgeError, "Credit balance"):
            bridge.ask("claude", "hello")
        project = self.project()
        self.written(project)
        self.assertIn("Credit balance", self.refused("ask", project=project)["message"])

    def test_no_other_program_can_be_named(self):
        with self.assertRaises(bridge.BridgeError):
            bridge.find("bash")
        self.assertEqual(self.refused("settings", ai="bash")["code"], "invalid")

    def test_where_it_is_looked_for_on_windows(self):
        names, folders = plat._names_and_dirs("claude", plat.WINDOWS)
        self.assertEqual(names, ["claude.exe", "claude.cmd"])
        self.assertIn(r"%USERPROFILE%\.local\bin", folders)
        self.assertIn(r"%APPDATA%\npm", folders)


@unittest.skipIf(os.name == "nt", "taskkill does it on Windows")
class WhatIsStopped(unittest.TestCase):
    def test_a_grandchild_that_left_the_group_ends_too(self):
        """Remotion's browser does: it was left behind by every preview nobody waited for."""
        sleeper = "import time; time.sleep(60)"
        parent = ("import subprocess, sys, time; child = subprocess.Popen([sys.executable, '-c', "
                  "%r], start_new_session=True); print(child.pid, flush=True); time.sleep(60)"
                  % sleeper)
        proc = subprocess.Popen([sys.executable, "-c", parent], stdout=subprocess.PIPE,
                                **plat.own_group())
        with proc.stdout:
            child = int(proc.stdout.readline())
        plat.end_process_tree(proc)
        for _ in range(100):
            try:
                os.kill(child, 0)
            except OSError:
                return
            time.sleep(0.05)
        self.fail("process %d still runs" % child)


class TheReader(unittest.TestCase):
    def test_which_one_on_each_system(self):
        self.assertEqual(ocr.reader(plat.MACOS), "vision")
        with mock.patch.object(plat, "find_binary", return_value=None):
            self.assertIsNone(ocr.reader(plat.WINDOWS))
        with mock.patch.object(plat, "find_binary", return_value="tesseract"):
            self.assertEqual(ocr.reader(plat.LINUX), "tesseract")

    def test_guesses_and_crumbs_are_left_out(self):
        output = json.dumps([["Export", 1.0], ["Sauver", 0.3], ["|x", 0.9]])
        with mock.patch.object(ocr, "reader", return_value="vision"), \
                mock.patch.object(ocr.ffmpeg, "run", return_value=(0, output, "")):
            self.assertEqual(ocr.read(Path("a.png")), ["Export"])


class TheStoryboard(_Studio):
    def test_the_moment_that_stands_for_a_scene(self):
        props = {"scenes": [{"id": "a", "from": 0, "durationInFrames": 100},
                            {"id": "b", "from": 60, "durationInFrames": 100}],
                 "captions": [{"scene": "a", "words": [{"from": 50, "to": 58}]}]}
        self.assertEqual(storyboard.moment(props, props["scenes"][0]), 54)
        self.assertEqual(storyboard.moment(props, props["scenes"][1]), 132)
        props["captions"] = []
        self.assertEqual(storyboard.moment(props, props["scenes"][0]), 59)  # b is coming in

    @unittest.skipUnless(node.available(), "needs the motion engine")
    def test_one_still_per_scene_and_per_opening_kept_for_next_time(self):
        project = self.project()
        plan = self.written(project)
        self.studio("hooks", project=project)
        told = self.studio("storyboard", project=project)
        self.assertEqual([item["id"] for item in told["scenes"]],
                         [item["id"] for item in plan["scenes"]])
        self.assertEqual(len(told["hooks"]), 3)
        self.assertEqual(self.ask("GET", "/api/projects/%s/files/%s" % (
            project, told["scenes"][0]["file"]))[1][:2], b"\xff\xd8")
        with mock.patch.object(node, "run_remotion") as drawn:
            self.assertEqual(self.studio("storyboard", project=project), told)
        drawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
