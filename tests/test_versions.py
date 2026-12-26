"""The long version and the translations: what is copied, what is refused, what is never said."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from democut import draft, facts, lengths, operations, qa, translate, versions
from democut.plan import parse_timecode
from democut.project import ProjectError
from tests.helpers import TempDirCase, make_image, requires_ffmpeg
from tests.test_draft import recording
from tests.test_openings import a_plan

README = ("# Box\n\nBox sorts your invoices by itself.\nEvery invoice keeps its original file.\n"
          "A preview shows each folder before anything moves.\n\n"
          "## The problem\n\nSorting invoices by hand takes hours every month.\n\n"
          "## Limitations\n\nBox does not read handwritten invoices yet.\n\n"
          "## Install\n\n```\npip install box\nbox sort inbox\n```\n")


class _Writer(operations.Call):
    """A client whose own model may be asked."""
    can_sample, author = True, "Tester"

    def __init__(self, reply):
        self.reply, self.asked = reply, []

    def sample(self, system, prompt, max_tokens):
        self.asked.append(prompt)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply(prompt) if callable(self.reply) else self.reply


class _Store(TempDirCase):
    def setUp(self):
        super().setUp()
        self.app = operations.App(self.path("store"))
        self.addCleanup(lambda: self.app.close())

    def do(self, name, /, **given):
        return operations.run(self.app, name, given).data

    def refused(self, name, /, **given):
        with self.assertRaises(ProjectError) as caught:
            self.do(name, **given)
        return str(caught.exception)

    def projects(self):
        return sorted(item["id"] for item in self.do("list_projects")["projects"])

    def written(self, **plan):
        project = self.do("create_project", name="Box", language="en")["id"]
        self.do("set_plan", project=project, plan=a_plan(**plan))
        return project


FRENCH = {"Pack it.": "Range tout.",
          "It packs a whole folder, in one go.": "Il range tout un dossier, en une fois.",
          "Every single file is there, none is lost.": "Tous les fichiers sont là, pas un ne manque.",
          "Try it": "Essaie", "Your turn now, on a folder of yours.": "À toi, sur un de tes dossiers."}


def in_french(lines):
    """A translation of the lines of a_plan. What it does not know gets a French sentence."""
    return {key: FRENCH.get(value, value if key.endswith("headline") else
                            "Une commande, et le dossier est rangé pour de bon.")
            for key, value in lines.items()}


def lines_in(prompt):
    return json.loads(prompt[prompt.index("\n{") + 1:prompt.rindex("}\n\nAnswer") + 1])


class Lengths(_Store):
    def test_only_two_are_known(self):
        problems = []
        self.assertEqual(lengths.parse(None, problems), "short")
        self.assertEqual(lengths.parse("long", problems), "long")
        self.assertEqual(problems, [])
        lengths.parse("endless", problems)
        self.assertIn("endless", problems[0])

    def test_a_plan_does_not_choose_how_long_it_may_last(self):
        project = self.app.store.open(self.written(length="long"))
        self.assertNotIn("length", project.compile(project.plan()))
        project.data["length"] = "long"
        self.assertEqual(project.compile(a_plan())["length"], "long")
        self.assertEqual(project.validate(a_plan())[1].length, "long")

    def test_the_check_holds_each_length_to_its_own_window(self):
        project = self.app.store.open(self.written())
        for length, good, bad in (("short", 27.0, 66.0), ("long", 66.0, 27.0)):
            project.data["length"] = length
            for duration, status in ((good, qa.PASS), (bad, qa.FAIL)):
                report = qa.Report("x.mp4") if hasattr(qa, "Report") else qa.QAReport("x.mp4")
                qa._check_duration(report, mock.Mock(duration=duration),
                                   project.compile(a_plan()))
                self.assertEqual(report.checks[-1].status, status, (length, duration))

    def test_the_rules_say_which_length(self):
        short, long = (self.do("get_plan_schema", **given)["rules"]
                       for given in ({}, {"length": "long"}))
        self.assertIn("20 to 35", " ".join(short))
        self.assertNotIn("20 to 35", " ".join(long))
        self.assertIn("60 to 75", " ".join(long))
        self.assertEqual(len(short), len(long))


class WhatDocumentsAdmit(unittest.TestCase):
    def read(self, text):
        return facts.read([{"input": "readme", "name": "README.md", "text": text}], [], "Box")

    def test_the_problem_and_the_limit_are_quoted_where_they_are_told(self):
        found = self.read(README)
        self.assertEqual(found.problem.text, "Sorting invoices by hand takes hours every month.")
        self.assertIn("handwritten", found.limit.text)
        self.assertTrue(found.limit.evidence.startswith("README.md#L"))

    def test_nothing_is_guessed_from_a_quality(self):
        found = self.read("# Box\n\nBox cannot lose a file.\nIt has no limits on file names.\n"
                          "You never wait for a folder.\n")
        self.assertIsNone(found.problem)
        self.assertIsNone(found.limit)


@requires_ffmpeg
class LongVersion(_Store):
    def material(self, seconds=52, images=2, language="en"):
        project = self.do("create_project", name="Box", language=language)["id"]
        paths = [self.path("README.md")]
        Path(paths[0]).write_text(README, encoding="utf-8")
        if seconds:
            paths.append(recording(self.path("work.mp4"), 640, 400, (300, 120), seconds))
        paths += [make_image(self.path("screen%d.png" % at), 900 + 10 * at, 600)
                  for at in range(images)]
        self.do("add_inputs", project=project, paths=paths)
        self.do("draft_plan", project=project)
        return project

    def test_it_tells_the_problem_the_proofs_and_the_limit_without_repeating(self):
        source = self.material()
        self.do("add_comment", project=source, text="25 secondes")
        self.do("add_comment", project=source, text="no emoji")
        before = self.do("get_project", project=source)
        made = self.do("make_version", project=source, kind="long")
        self.assertTrue(made["created"])
        self.assertEqual((made["length"], made["language"], made["revision"]), ("long", "en", 1))
        self.assertTrue(60 <= made["duration"] <= 75, made["duration"])
        self.assertTrue(any("25 secondes" in note for note in made["notes"]), made["notes"])
        self.assertIn("60 to", json.dumps(self.do("get_plan_schema", length="long")["rules"]))
        after = self.do("get_project", project=source)
        self.assertEqual(before, after)

        version = self.do("get_project", project=made["project"])
        self.assertEqual(version["version_of"], {"project": source, "name": "Box"})
        self.assertEqual([item["text"] for item in version["comments"]], ["no emoji"])
        plan = self.do("get_plan", project=made["project"])["plan"]
        self.assertEqual(plan["project"], "box")        # what the end card says, not "box 60 s"
        scenes = plan["scenes"]
        told = {scene["label"]: scene for scene in scenes if scene.get("label")}
        self.assertEqual(told["The problem"]["voice"],
                         "Sorting invoices by hand takes hours every month.")
        self.assertIn("handwritten", told["The limit"]["voice"])
        self.assertIn("README.md#L", told["The limit"]["evidence"])
        self.assertIs(told["The limit"], scenes[-2])
        self.assertIn("judge", scenes[-1]["title"])
        shown = sorted((parse_timecode(scene["in"]), parse_timecode(scene["out"]))
                       for scene in scenes[1:] if scene["type"] == "capture")
        self.assertGreater(len(shown), 4)
        for (_, end), (start, _) in zip(shown, shown[1:]):
            self.assertLessEqual(end, start + 0.001)
        # Its files are its own: the first project can go.
        project = self.app.store.open(made["project"])
        for record in project.data["inputs"]:
            path = project.input_path(record)
            self.assertTrue(path.is_file())
            self.assertIn(project.folder.resolve(), path.resolve().parents)

        self.assertIn(made["project"], self.refused("make_version", project=source, kind="long"))
        self.assertIn("long version already",
                      self.refused("make_version", project=made["project"], kind="long"))
        again = self.do("draft_plan", project=made["project"])
        self.assertTrue(60 <= again["duration"] <= 75, again["duration"])
        self.assertEqual([item["project"] for item in versions.family(
            self.app.store, self.app.store.open(made["project"]))], [source, made["project"]])

    def test_too_little_to_show_is_refused_and_leaves_nothing(self):
        source = self.material(seconds=0, images=2)
        said = self.refused("make_version", project=source, kind="long")
        self.assertIn("4 real proofs, there are 3 here", said)
        self.assertEqual(self.projects(), [source])

    def test_a_short_recording_does_not_fill_a_minute(self):
        source = self.material(seconds=20, images=0)
        self.assertIn("seconds to show", self.refused("make_version", project=source, kind="long"))
        self.assertEqual(self.projects(), [source])

    def test_a_recording_where_nothing_moves_proves_nothing(self):
        path = recording(self.path("still.mp4"), 640, 400, (300, 120), 40)
        from democut import ffmpeg
        frozen = self.path("frozen.mp4")
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "color=c=0x202020:size=640x400:rate=10:duration=40",
                       "-pix_fmt", "yuv420p", frozen])
        counted = []
        for name, file in (("moving", path), ("frozen", frozen)):
            project = self.do("create_project", name=name)["id"]
            self.do("add_inputs", project=project, paths=[file])
            counted.append(draft._Maker(self.app.store.open(project), True, "long").proofs())
        self.assertGreaterEqual(counted[0], 4)
        self.assertEqual(counted[1], 0)

    def test_the_clients_model_writes_it_before_anything_is_made(self):
        source = self.material()

        def reply(prompt):
            self.assertEqual(self.projects(), [source])
            self.assertIn("the limit", prompt)
            return json.dumps({"scenes": [{"id": "proof-2", "voice": "The preview comes first.",
                                           "source": "README.md#L5"}]})
        call = _Writer(reply)
        made = operations.run(self.app, "make_version", {"project": source, "kind": "long"},
                              call).data
        self.assertNotIn("writing", made)
        scenes = self.do("get_plan", project=made["project"])["plan"]["scenes"]
        self.assertEqual(scenes[2]["voice"], "The preview comes first.")

    def test_a_take_of_the_short_version_is_not_spoken_in_the_long_one(self):
        from tests.helpers import make_voice_file
        source = self.material()
        self.do("add_inputs", project=source, paths=[make_voice_file(self.path("take.wav"), 3.0)])
        made = self.do("make_version", project=source, kind="long")
        self.assertTrue(any("take.wav" in note for note in made["notes"]))
        self.assertNotIn("audio", [item["kind"] for item in self.do(
            "get_project", project=made["project"])["inputs"]])


class Translation(_Store):
    def test_it_lists_the_words_and_nothing_else(self):
        plan = a_plan(keyword="pack a folder", source_label="REAL DEMO", post={
            "captions": ["One.", "Two."], "hashtags": ["#box"], "title": "Box"})
        plan["scenes"][0].update(sticker=["NEW", {"text": "FAST"}], note="for me",
                                 counter={"value": 3, "source": "README.md", "label": "files"})
        plan["scenes"][-1]["subtitle"] = "pip install box"
        found = {line.path: line.text for line in translate.lines(plan, ["pip install box"])}
        for path in ("scenes/hook/voice", "scenes/hook/sticker/0", "scenes/hook/sticker/1/text",
                     "scenes/hook/counter/label", "hook_variants/hook-a/voice", "keyword",
                     "source_label", "post/captions/1", "post/hashtags/0", "scenes/cta/title"):
            self.assertIn(path, found)
        for word in ("subtitle", "evidence", "note", "source\"", "query", "lines"):
            self.assertFalse([path for path in found if path.endswith(word)], word)
        plan["scenes"][-1]["subtitle"] = "box.example.com/start"
        self.assertNotIn("scenes/cta/subtitle", [line.path for line in translate.lines(plan)])
        plan["scenes"][-1]["subtitle"] = "AVANT/APRÈS"
        self.assertIn("scenes/cta/subtitle", [line.path for line in translate.lines(plan)])

    def test_without_words_it_asks_and_makes_nothing(self):
        source = self.written()
        asked = self.do("make_version", project=source, kind="translated", language="fr")
        self.assertIsNone(asked["project"])
        self.assertFalse(asked["created"])
        self.assertIn("from English to French", asked["writing"]["prompt"])
        self.assertIn("scenes/hook/voice", lines_in(asked["writing"]["prompt"]))
        self.assertEqual(self.projects(), [source])

    def test_it_makes_a_version_then_brings_it_up_to_date(self):
        source = self.written(voice={"engine": "pocket", "name": "alba"})
        self.do("add_comment", project=source, text="no emoji")
        words = in_french(lines_in(self.do("make_version", project=source, kind="translated",
                                           language="fr")["writing"]["prompt"]))
        made = self.do("make_version", project=source, kind="translated", language="fr",
                       words=words)
        self.assertEqual((made["project"], made["created"], made["language"], made["length"]),
                         ("box-fr", True, "fr", "short"))
        self.assertTrue(any("alba does not speak French" in note for note in made["notes"]))
        first, plan = (self.do("get_plan", project=name)["plan"] for name in (source, "box-fr"))
        self.assertEqual(plan["language"], "fr")
        self.assertEqual(plan["voice"], {"engine": "pocket"})
        self.assertEqual(plan["scenes"][0]["voice"], "Range tout.")
        for one, other in zip(first["scenes"], plan["scenes"]):
            for key in ("id", "type", "evidence", "lines", "source", "in", "out"):
                self.assertEqual(one.get(key), other.get(key))
        self.assertEqual(len(self.do("get_project", project="box-fr")["comments"]), 1)

        words["scenes/hook/voice"] = "Range tout, vite."
        again = self.do("make_version", project=source, kind="translated", language="fr",
                        words=words)
        self.assertEqual((again["project"], again["created"], again["revision"]),
                         ("box-fr", False, 2))
        self.assertEqual(self.projects(), ["box", "box-fr"])
        old = self.do("get_plan", project="box-fr", revision=1)["plan"]
        self.assertEqual(old["scenes"][0]["voice"], "Range tout.")

    def test_a_wrong_translation_is_refused_with_everything_wrong(self):
        plan = a_plan()
        plan["scenes"][1]["voice"] = "It packs 1,200 files in 2.5 seconds, in one go."
        source = self.do("create_project", name="Box", language="en")["id"]
        self.do("set_plan", project=source, plan=plan)
        good = in_french(lines_in(translate.request(self.app.store.open(source), "fr")))
        good["scenes/pack/voice"] = "Il range 1 200 fichiers en 2,5 secondes, d'un coup."
        translate.apply(self.app.store.open(source), "fr", good)    # the same numbers, in French

        bad = dict(good, **{"scenes/pack/voice": "Il range 1 300 fichiers en 2,5 secondes.",
                            "scenes/none/voice": "Rien."})
        del bad["scenes/cta/title"]
        said = self.refused("make_version", project=source, kind="translated", language="fr",
                            words=bad)
        for part in ("scenes/pack/voice: the numbers", "scenes/none/voice: no such line",
                     "scenes/cta/title: the translation is missing"):
            self.assertIn(part, said)
        same = lines_in(translate.request(self.app.store.open(source), "fr"))
        self.assertIn("in English, not in French", self.refused(
            "make_version", project=source, kind="translated", language="fr", words=same))
        self.assertEqual(self.projects(), [source])

    def test_what_makes_no_sense_is_refused(self):
        source = self.written()
        ask = lambda **given: self.refused("make_version", project=source, **given)  # noqa: E731
        self.assertIn("already in English", ask(kind="translated", language="en"))
        self.assertIn("which one", ask(kind="translated"))
        self.assertIn("only for a translation", ask(kind="long", language="fr"))
        empty = self.do("create_project", name="Empty")["id"]
        self.assertIn("no plan to translate", self.refused(
            "make_version", project=empty, kind="translated", language="fr"))

    def test_the_clients_model_translates_or_the_question_comes_back(self):
        source = self.written()
        given = {"project": source, "kind": "translated", "language": "fr"}
        for reply in ("no idea", operations.Declined("not now")):
            call = _Writer(reply)
            answer = operations.run(self.app, "make_version", given, call).data
            self.assertIsNone(answer["project"])
            self.assertIn("was not used", answer["notes"][0])
            self.assertIn("prompt", answer["writing"])
        call = _Writer(lambda prompt: json.dumps({"words": in_french(lines_in(prompt))}))
        made = operations.run(self.app, "make_version", given, call).data
        self.assertEqual((made["project"], len(call.asked)), ("box-fr", 1))
        history = self.do("get_project", project="box-fr")["revisions"]
        self.assertEqual(history[0]["author"], "Tester")

    def test_a_version_that_cannot_be_saved_leaves_no_folder(self):
        source = self.written()
        words = in_french(lines_in(translate.request(self.app.store.open(source), "fr")))
        with mock.patch("democut.project.Project.save_plan", side_effect=ProjectError("full")):
            self.assertIn("full", self.refused("make_version", project=source, language="fr",
                                               kind="translated", words=words))
        self.assertEqual(self.projects(), [source])

    def test_another_file_under_the_same_name_is_not_overwritten(self):
        source = self.written()
        self.do("add_inputs", project=source, text="# Box\n\nBox packs.\n")
        words = in_french(lines_in(translate.request(self.app.store.open(source), "fr")))
        given = dict(project=source, kind="translated", language="fr", words=words)
        self.do("make_version", **given)
        other = self.app.store.open("box-fr")
        with other.editing() as data:
            data["inputs"][0]["bytes"] += 1
        self.assertIn("not the same file", self.refused("make_version", **given))

    def test_a_language_without_a_free_voice_says_so(self):
        source = self.app.store.open(self.written(voice={"engine": "pocket", "name": "alba"}))
        words = {line.path: "Alles in een map, klaar voor gebruik."
                 for line in translate.of(source, "nl")[1]}
        for key in words:
            if key.endswith(("title", "headline")):
                words[key] = "Probeer het"
        plan, said = translate.apply(source, "nl", words)
        self.assertNotIn("voice", plan)
        self.assertTrue(any("no free voice" in item for item in said))
        with self.assertRaisesRegex(ProjectError, "came back as they were, not in Dutch"):
            translate.apply(source, "nl", {line.path: line.text
                                           for line in translate.of(source, "nl")[1]})


if __name__ == "__main__":
    unittest.main()
