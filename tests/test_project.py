"""The project folder: what gets in, what stays out, and what is remembered."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from democut import ffmpeg, jobs, project as project_module, sniff
from democut.plan import PlanError
from democut.project import ProjectError, Store, clean_name, slug
from tests.helpers import make_clip, make_image, make_voice_file, minimal_plan, requires_ffmpeg

README = "# Box\n\nIt sorts invoices.\n"


def tree(folder):
    """Every file with its content, to prove that nothing moved."""
    return {path.relative_to(folder).as_posix(): path.read_bytes()
            for path in sorted(Path(folder).rglob("*")) if path.is_file()}


class _Case(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="democut projét "))
        self.addCleanup(shutil.rmtree, str(self.folder), True)
        self.store = Store(self.folder / "projects")
        self.project = self.store.create("My box")
        self.given = self.folder / "given"
        self.given.mkdir()

    def write(self, name, data):
        path = self.given / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    def refused(self, path, *words, **more):
        before = tree(self.project.folder / "inputs")
        with self.assertRaises(ProjectError) as caught:
            self.project.add_file(path, **more)
        for word in words:
            self.assertIn(word, str(caught.exception))
        self.assertNotIn(str(Path.home()), str(caught.exception))
        self.project.read()
        self.assertEqual(tree(self.project.folder / "inputs"), before)
        self.assertEqual(self.project.data.get("reserved", []), [])
        return caught.exception


class Names(_Case):
    def test_folder_names_every_system_accepts(self):
        for name, wanted in (("Démo vidéo (2)", "demo-video-2"), ("CON", "x-con"),
                             ("lpt1", "x-lpt1"), ("日本", "project"), ("a" * 80, "a" * 28),
                             ("../../etc", "etc"), ("C:\\Windows", "c-windows")):
            self.assertEqual(self.store.create(name).folder.name, wanted)
        self.assertEqual(self.store.create("CON").id, "x-con-2")
        for name in ("", "  ", "a" * 81):
            with self.assertRaises(ProjectError):
                self.store.create(name)

    def test_names_that_came_from_windows(self):
        for name, wanted in (("C:\\Users\\me\\Mon écran.png", "Mon écran.png"),
                             ("..\\..\\x.png", "x.png"), ("a\x00b\n.png", "ab.png"),
                             ("con<>:|?*.png. ", "con.png"), ("..", "file"), ("", "file")):
            self.assertEqual(clean_name(name), wanted)
        self.assertEqual(slug("nul"), "x-nul")

    def test_only_an_id_opens_a_project(self):
        for name in ("..", "../projects/my-box", "My box", "", None, "my-box/", "a\x00"):
            with self.assertRaises(ProjectError) as caught:
                self.store.open(name)
            self.assertEqual(caught.exception.code, "not_found")

    def test_a_copied_or_broken_folder(self):
        shutil.copytree(str(self.project.folder), str(self.store.root / "twin"))
        self.assertEqual(self.store.open("twin").id, "twin")
        (self.store.root / "twin" / "project.json").write_text("{", encoding="utf-8")
        self.assertEqual([item.id for item in self.store.list()], ["my-box"])

    def test_paths_inside(self):
        for path in ("../x", "a/../../x", "/etc/passwd", "C:/x", "a\\..\\..\\x", ".lock", "a//b",
                     "inputs/.x", "a\x00", "", "."):
            with self.assertRaises(ProjectError):
                self.project.inside(path)
        self.assertEqual(self.project.relative(self.project.inside("inputs\\a.png")),
                         "inputs/a.png")


class Texts(_Case):
    def test_the_content_decides(self):
        for name, data, kind in (("a.png", README, "markdown"), ("notes.txt", "plain", "text"),
                                 ("README.md", "plain", "markdown"),
                                 ("old.txt", "prix : 3 €".encode("cp1252"), "text"),
                                 ("wide.txt", "é".encode("utf-16"), "text"),
                                 ("MZ.txt", "MZ is how this note starts", "text")):
            record = self.project.add_file(self.write(name, data))[0]
            self.assertEqual(record["kind"], kind, name)
            self.assertNotIn("media", record)
        texts = {item["name"]: item["text"] for item in self.project.sources()}
        self.assertEqual((texts["old.txt"], texts["wide.txt"]), ("prix : 3 €", "é"))

    def test_what_is_never_taken(self):
        for name, data, word in (
                ("tool.mp4", b"MZ\x90\x00\x03", "a Windows program"),
                ("doc.png", b"%PDF-1.7\n", "PDF"), ("a.txt", b"PK\x03\x04\x00", "archive"),
                ("logo.svg", "<svg xmlns='x'/>", "SVG"), ("empty.png", b"", "empty"),
                ("shot.heic", b"\0\0\0\x18ftypheic", "HEIC"), ("x.bin", bytes(range(9)), "not a"),
                ("note.txt", "-----BEGIN OPENSSH PRIVATE KEY-----", "private key")):
            self.refused(self.write(name, data), word)
        self.refused(self.given / "nothing.png", "no such file")
        self.refused("given/a.txt", "full path")

    def test_private_files_whatever_they_hold(self):
        for name in (".env", ".env.local", "prod.env", ".npmrc", "id_rsa", "server.pem",
                     "secrets.yaml", "credentials", ".ssh/config", ".aws/x.txt"):
            self.refused(self.write(name, "harmless"), "does not read")
        plain = self.write("a.txt", "harmless")
        for name in (".env", "C:\\me\\.env", "x/server.key"):    # what an upload is called
            self.refused(plain, "does not read", name=name)

    def test_a_link_does_not_hide_a_private_file(self):
        secret = self.write(".env", "harmless")
        try:
            (self.given / "notes.txt").symlink_to(secret)
        except OSError:
            self.skipTest("links need a privilege here")
        self.refused(self.given / "notes.txt", "does not read")

    def test_limits(self):
        with mock.patch.object(project_module, "MAX_TEXT_BYTES", 10):
            self.refused(self.write("a.txt", "x" * 11), "over the 10 B limit")
            with self.assertRaises(ProjectError):
                self.project.add_text("x" * 11)
        with mock.patch.object(project_module, "MAX_INPUTS", 1):
            self.project.add_text("one")
            self.refused(self.write("a.txt", "two"), "1 inputs at most")

    def test_secrets_and_the_home_folder_are_hidden(self):
        home = str(Path.home())
        self.project.add_text("Key sk-ant-api03-%s in %s/x" % ("a1B2" * 12, home), "n.md")
        self.project.comment("see %s/clip" % home)
        text = self.project.sources()[0]["text"]
        self.assertNotIn("a1B2a1B2", text)
        self.assertNotIn(home, text)
        self.assertNotIn(home, json.dumps(self.project.view()))

    def test_two_writers_lose_nothing(self):
        def add(number):
            Store(self.store.root).open("my-box").add_text("note %d" % number, "note.txt")

        threads = [threading.Thread(target=add, args=(number,)) for number in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.project.read()
        self.assertEqual(len({item["id"] for item in self.project.data["inputs"]}), 12)
        self.assertEqual(len(self.project.sources()), 12)
        self.assertFalse((self.project.folder / ".lock").exists())


class Repos(_Case):
    def setUp(self):
        super().setUp()
        self.write("app/README.md", README)
        self.write("app/package.json", json.dumps({
            "name": "box", "version": "1.2.0", "description": "Sorts.",
            "scripts": {"postinstall": "touch ran"}, "bin": {"box": "cli.js"}}))
        self.write("app/.env", "TOKEN=hunter2")
        self.write("app/src/main.js", "secretSource()")
        self.write("app/node_modules/x/logo.png", b"\x89PNG\r\n\x1a\n")
        self.app = self.given / "app"

    @requires_ffmpeg
    def test_it_reads_what_the_repo_says_and_changes_nothing(self):
        make_image(self.write("app/docs/shot.png", b""))
        before = tree(self.app)
        record = self.project.add_file(self.app)[0]
        self.assertEqual((record["kind"], record["metadata"]["name"],
                          record["metadata"]["version"]), ("repo", "box", "1.2.0"))
        self.assertEqual(record["media_found"], ["docs/shot.png"])
        told = json.dumps(self.project.sources())
        self.assertIn("sorts invoices", told)
        for hidden in ("hunter2", "secretSource", "postinstall"):
            self.assertNotIn(hidden, told + json.dumps(self.project.view()))
        shot = self.project.add_file("%s/docs/shot.png" % record["id"])[0]
        self.assertEqual((shot["kind"], shot["id"]), ("image", "shot"))
        self.assertEqual(tree(self.app), before)
        for path in ("app/src/main.js", "app/../.env", "app/docs/../.env"):
            self.refused(path)

    def test_a_link_out_of_the_repo(self):
        (self.app / "README.md").unlink()
        outside = self.write("outside.md", "# Not yours")
        try:
            (self.app / "README.md").symlink_to(outside)
        except OSError:
            self.skipTest("links need a privilege here")
        self.project.add_file(self.app)
        self.assertNotIn("Not yours", json.dumps(self.project.sources()))

    def test_folders_that_are_too_much(self):
        self.refused(Path.home(), "home folder")
        self.refused(Path(self.given.anchor), "whole disk")
        self.refused(self.folder, "contains the DemoCut project")
        self.write("nothing/x.js", "x")
        self.refused(self.given / "nothing", "no README")


@requires_ffmpeg
class Media(_Case):
    def test_each_kind_by_its_content(self):
        clip = Path(make_clip(self.given / "clip.mp4", 320, 180, 2.0))
        lying = clip.rename(self.given / "photo.png")
        voice = make_voice_file(self.given / "take.wav")
        made = [self.project.add_file(path)[0] for path in (
            lying, voice, make_image(self.given / "shot.png", 640, 480))]
        self.assertEqual([item["kind"] for item in made], ["video", "audio", "image"])
        self.assertEqual(made[0]["stored"], "inputs/photo.mp4")
        self.assertEqual((made[0]["media"]["width"], made[0]["media"]["height"]), (320, 180))
        self.assertAlmostEqual(made[0]["media"]["duration"], 2.0, delta=0.1)
        self.assertEqual(made[2]["media"]["duration"], 0.0)

    def test_a_gif_gets_a_copy_that_plays_and_a_still_gif_is_a_picture(self):
        moving, still = self.given / "a.gif", self.given / "b.gif"
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=164x94:rate=5:duration=2",
                       "-vf", "format=rgb24,crop=161:91:0:0:exact=1", str(moving)])
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=160x90:rate=1:duration=1",
                       "-frames:v", "1", str(still)])
        record = self.project.add_file(moving)[0]
        self.assertEqual(record["kind"], "gif")
        info = ffmpeg.probe(self.project.input_path(record, playable=True))
        self.assertEqual((info.video.codec, info.display_size()), ("h264", (162, 92)))
        self.assertEqual(self.project.add_file(still)[0]["kind"], "image")

    def test_damaged_media(self):
        whole = Path(make_clip(self.given / "w.mp4", 320, 180, 2.0)).read_bytes()
        self.refused(self.write("cut.mp4", whole[:len(whole) // 2]), "damaged")
        self.refused(self.write("bad.png", b"\x89PNG\r\n\x1a\n" + b"x" * 90), "damaged")

    def test_a_copy_or_the_file_where_it_is(self):
        clip = Path(make_clip(self.given / "clip.mp4", 320, 180, 2.0))
        copied = self.project.add_file(clip, "copy")[0]
        linked = self.project.add_file(clip, "reference")[0]
        with mock.patch.object(project_module, "COPY_LIMIT", 10):
            self.assertNotIn("stored", self.project.add_file(clip)[0])
        self.assertEqual([linked["id"], self.project.input_view(linked)["mode"]],
                         ["clip-2", "reference"])
        self.project.remove_input("clip-2")
        self.assertTrue(clip.is_file())
        linked = self.project.add_file(clip, "reference")[0]
        clip.write_bytes(b"changed")
        with self.assertRaises(ProjectError) as caught:
            self.project.input_path(linked)
        self.assertIn("add it again", str(caught.exception))
        self.assertTrue(self.project.input_path(copied).is_file())

    def test_a_picture_too_large(self):
        with mock.patch.object(project_module, "MAX_SIDE", 500):
            self.refused(make_image(self.given / "big.png", 640, 480), "640x480 is over")


@requires_ffmpeg
class Plans(_Case):
    def setUp(self):
        super().setUp()
        self.project.add_file(make_clip(self.given / "clip.mp4", 640, 360, 4.0))
        self.project.add_file(make_voice_file(self.given / "take.wav"))

    def plan(self, **scene):
        plan = minimal_plan("clip")
        plan["scenes"][1].update(scene)
        return plan

    def test_sources_are_inputs_and_nothing_else(self):
        for source in ("/etc/passwd", "../../project.json", str(self.given / "clip.mp4"),
                       "take", "nothing"):
            with self.assertRaises(PlanError) as caught:
                self.project.save_plan(self.plan(source=source), "test", "")
            self.assertIn("scenes[1].source", str(caught.exception))
        plan = self.plan()
        plan["voice"] = {"engine": "files", "dir": "/tmp"}
        with self.assertRaises(PlanError):
            self.project.save_plan(plan, "test", "")
        plan["voice"] = {"engine": "elevenlabs"}
        with self.assertRaises(PlanError) as caught:
            self.project.save_plan(plan, "test", "")
        self.assertIn("paid", str(caught.exception))
        self.assertEqual(self.project.data["revision"], 0)

    def test_revisions_comments_and_style(self):
        first, _ = self.project.save_plan(self.plan(), "test", "first")
        note = self.project.comment("say it is free", scene="proof")
        self.assertEqual(note["status"], "open")
        with self.assertRaises(ProjectError):
            self.project.comment("x", scene="nine")
        with self.assertRaises(ProjectError):
            self.project.save_plan(self.plan(), "test", "", resolves=["c9"])
        second, _ = self.project.save_plan(self.plan(voice="It is free."), "test", "second",
                                           resolves=[note["id"]])
        self.assertEqual((first, second), (1, 2))
        self.assertEqual(self.project.plan(1)["scenes"][1]["voice"], "Et voici la preuve.")
        self.assertEqual(self.project.plan()["scenes"][1]["source"], "clip")
        self.project.read()
        self.assertEqual((self.project.data["comments"][0]["status"],
                          self.project.data["comments"][0]["revision"]), ("done", 2))
        self.project.set_style({"accent": "orange"})
        built = json.loads(self.project.plan_path.read_text(encoding="utf-8"))
        self.assertEqual(built["style"]["accent"], "orange")
        self.assertEqual(built["scenes"][1]["source"], "../inputs/clip.mp4")
        with self.assertRaises(ProjectError) as caught:
            self.project.remove_input("clip")
        self.assertIn("used by the current plan (proof)", str(caught.exception))
        self.project.remove_input("take")
        self.assertEqual([path.name for path in (self.project.folder / "inputs").iterdir()],
                         ["clip.mp4"])


class Renders(_Case):
    def setUp(self):
        super().setUp()
        self.jobs = jobs.Jobs(self.store)
        self.addCleanup(self.jobs.close)

    def test_nothing_to_render(self):
        with self.assertRaises(ProjectError) as caught:
            self.jobs.submit(self.project)
        self.assertIn("no plan", str(caught.exception))

    def test_a_paid_voice_is_only_started_by_a_person(self):
        with mock.patch.dict(os.environ, {"DEMOCUT_VOICE_ENGINE": "elevenlabs"}):
            with self.assertRaises(ProjectError) as caught:
                self.jobs.submit(self.project)
        self.assertIn("paid", str(caught.exception))

    def test_a_render_whose_program_died(self):
        output = self.project.new_output("draft", "ffmpeg")
        path = self.project.folder / output["folder"] / jobs.FILE
        record = {"job": output["job"], "state": jobs.RUNNING, "alive": 0, "message": ""}
        path.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.jobs.status(output["job"])["state"], jobs.INTERRUPTED)
        for name in ("my-box.r9", "my-box", "../x.r1", "my-box.r../1", None):
            with self.assertRaises(ProjectError):
                self.jobs.status(name)

    def test_messages_hide_the_home_folder(self):
        told = jobs.explain(FileNotFoundError(2, "No such file", str(Path.home() / "x.mp4")))
        self.assertNotIn(str(Path.home()), told)


class Sniffing(unittest.TestCase):
    def test_a_character_cut_by_the_window(self):
        data = ("é" * sniff.HEAD).encode("utf-8")[:sniff.HEAD - 1]
        self.assertEqual(sniff.sniff_bytes(data, "a.txt").kind, "text")

    def test_the_error_page_of_a_failed_download_is_not_a_picture(self):
        for name in ("demo.png", "DEMO.MP4", "voice.wav"):
            found = sniff.sniff_bytes(b"404: not found\n", name)
            self.assertIsNone(found.kind)
            self.assertIn("only text", found.reason)
        self.assertEqual(sniff.sniff_bytes(b"404: not found\n", "log").kind, "text")

    def test_a_missing_ffmpeg_is_not_a_damaged_file(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        path = Path(folder) / "a.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
        for code, said in ((127, "doctor"), (1, "damaged")):
            error = ffmpeg.FFmpegError(["ffmpeg"], code, "no")
            with mock.patch.object(ffmpeg, "probe", side_effect=error):
                self.assertIn(said, sniff.sniff(path).reason)


if __name__ == "__main__":
    unittest.main()
