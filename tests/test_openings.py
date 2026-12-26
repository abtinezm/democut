"""One video, several openings: what they share, what it looks like joined, and who chooses."""

from __future__ import annotations

import copy
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from democut import cache, ffmpeg, jobs, motion, openings, operations
from democut import platform_support as plat
from democut.plan import EditPlan
from democut.project import ProjectError
from tests.helpers import TempDirCase, requires_ffmpeg
from tests.test_studio import _Studio


def _line(name, voice, output="ok"):
    return {"id": name, "type": "terminal", "headline": name,
            "lines": ["$ box " + name, output], "voice": voice, "evidence": "ran by hand"}


def a_plan(**more):
    return dict({
        "version": 1, "project": "box", "language": "en", "preset": "studio",
        "voice": {"engine": "none"},
        "hook_variants": [dict(_line("hook-a", "One command, and the whole folder is packed for "
                                               "good, with every single file inside."))],
        "scenes": [_line("hook", "Pack it."), _line("pack", "It packs a whole folder, in one go."),
                   _line("list", "Every single file is there, none is lost."),
                   {"id": "cta", "type": "cta", "title": "Try it", "voice": "Your turn now, on a folder of yours.",
                    "evidence": "framing, no factual claim"}]}, **more)


class Swapping(unittest.TestCase):
    def test_a_variant_takes_the_place_and_the_old_opening_takes_its_own(self):
        plan = a_plan()
        kept = copy.deepcopy(plan)
        made = openings.opened_by(plan, "hook-a")
        self.assertEqual(plan, kept)
        self.assertEqual(made["scenes"][0], dict(plan["hook_variants"][0], id="hook"))
        self.assertEqual(made["hook_variants"][0], dict(plan["scenes"][0], id="hook-a"))
        self.assertEqual(openings.opened_by(made, "hook-a"), plan)
        self.assertEqual(openings.opened_by(plan, "hook"), plan)
        self.assertEqual(openings.names(plan), ["hook", "hook-a"])

    def test_an_unknown_opening_is_refused_with_the_known_ones(self):
        with self.assertRaises(ProjectError) as caught:
            openings.opened_by(a_plan(), "z")
        self.assertEqual(caught.exception.code, "not_found")
        self.assertIn("hook, hook-a", str(caught.exception))


@requires_ffmpeg
class TheSharedEnd(TempDirCase):
    def props(self, raw, name):
        folder = Path(self.path(name))
        motion.write_props(EditPlan(raw, base_dir=self.path("")), folder)
        return json.loads((folder / "props.json").read_text(encoding="utf-8")), folder / "public"

    def key(self, raw, name):
        return openings.end_key(*self.props(raw, name), [18, False])

    def test_an_opening_that_talks_longer_moves_the_end_and_does_not_change_it(self):
        plan = a_plan()
        (short, here), (long, there) = (self.props(openings.opened_by(plan, hook), hook)
                                        for hook in openings.names(plan))
        self.assertNotEqual(short["scenes"][2]["from"], long["scenes"][2]["from"])
        self.assertEqual(openings.end_key(short, here, 1), openings.end_key(long, there, 1))
        self.assertNotEqual(openings.end_key(short, here, 1), openings.end_key(short, here, 2))

    def test_anything_that_shows_after_the_join_is_another_end(self):
        same = self.key(a_plan(), "same")
        later = a_plan()
        later["scenes"][2]["lines"][1] = "other"
        self.assertNotEqual(self.key(later, "later"), same)
        said = a_plan()
        said["scenes"][3]["voice"] = "Your turn next."
        self.assertNotEqual(self.key(said, "said"), same)
        self.assertNotEqual(self.key(a_plan(style={"accent": "#FF0000"}), "style"), same)
        second = a_plan()           # it is over before the join
        second["scenes"][1]["lines"][1] = "ko"
        self.assertEqual(self.key(second, "second"), same)

    def test_a_film_with_nothing_after_its_second_scene_is_drawn_whole(self):
        raw = a_plan()
        del raw["scenes"][1:3]
        self.assertIsNone(openings.joint(self.props(raw, "two")[0]))

    def test_two_pieces_are_joined_and_the_end_is_drawn_once(self):
        drawn = []

        def render(given, output, frames):
            """Every frame of a piece, as a grey that says which piece it is."""
            first, last = (int(part) for part in frames.split("-"))
            props = json.loads(given.read_text(encoding="utf-8"))
            drawn.append((first, last, props.get("clock")))
            ffmpeg.ffmpeg(["-f", "lavfi", "-i", "color=%s:s=72x128:r=30" % (
                "white" if first else "black"), "-frames:v", str(last - first + 1),
                "-pix_fmt", "yuv420p", "-c:v", "libx264", str(output)])

        plan, kept = a_plan(), cache.RenderCache(Path(self.path("cache")), enabled=True)
        answers, films = [], []
        for hook in openings.names(plan):
            props, public = self.props(openings.opened_by(plan, hook), hook)
            work = Path(self.path("work-" + hook))
            work.mkdir()
            plat.write_text(work / "props.json", json.dumps(props))
            output = work / "whole.mp4"
            answers.append(openings.draw(props, public, work, output, render, kept, 1))
            films.append(props)
            cut, total = openings.joint(props), props["output"]["durationInFrames"]
            seen = ffmpeg.probe(output)
            self.assertAlmostEqual(seen.duration, total / 30.0, delta=0.05)
            # Seeking lands on the next frame: half a frame before is that one.
            for at, white in ((cut - 1, False), (cut, True), (total - 1, True)):
                grey = ffmpeg.read_gray_frame(output, (at - 0.5) / 30.0, (0, 0, 72, 128))[0]
                self.assertEqual(grey[0] > 128, white, (hook, at))
        self.assertEqual(answers, [False, True])
        self.assertEqual(len(drawn), 3)     # an end, and two openings
        shift = films[0]["scenes"][2]["from"] - films[1]["scenes"][2]["from"]
        self.assertEqual(drawn[1][2], {"shift": 0,
                                       "total": films[0]["output"]["durationInFrames"]})
        self.assertEqual(drawn[2][2], {"shift": shift,
                                       "total": films[0]["output"]["durationInFrames"]})


class Versions(_Studio):
    """Through the operations, with a renderer that only leaves a folder."""

    def setUp(self):
        super().setUp()

        def render(project_folder, plan, folder, record, voice_engine, wants_qa):
            plat.write_text(folder / "final.mp4", plan.scenes[0].voice)
            record["duration"] = 20.0

        patched = mock.patch.object(jobs, "_render", render)
        patched.start()
        self.addCleanup(patched.stop)

    def planned(self, plan=None):
        project = self.do("create_project", name="Box")["id"]
        self.do("set_plan", project=project, plan=plan or a_plan())
        return project

    def film(self, project, work):
        outputs = self.do("get_project", project=project)["outputs"]
        folder = next(item["folder"] for item in outputs if item["job"] == work["job"])
        return (self.app.store.open(project).folder / folder / "final.mp4").read_text(
            encoding="utf-8")

    def latest(self, project):
        """Which render is meant when none is named."""
        return operations._done(self.app, {"project": project})["work"]["job"]

    def test_one_render_per_opening_then_one_is_kept(self):
        project = self.planned()
        done = self.do("render_hooks", project=project, wait=True)
        self.assertEqual([item["hook"] for item in done["versions"]], ["hook", "hook-a"])
        self.assertEqual([item["title"] for item in done["versions"]], ["hook", "hook-a"])
        self.assertIn("Post one version", done["notes"][0])
        works = [item["job"] for item in done["versions"]]
        self.assertEqual([(work["state"], work["hook"]) for work in works],
                         [("done", "hook"), ("done", "hook-a")])
        self.assertEqual(self.film(project, works[0]), "Pack it.")
        self.assertIn("One command", self.film(project, works[1]))

        def seen():
            return {item["opens"]: item["job"]
                    for item in self.studio("versions", project=project)["versions"]}

        self.assertEqual(seen(), {"hook": works[0]["job"], "hook-a": works[1]["job"]})
        aside = [item["aside"] for item in self.studio("outputs", project=project)["outputs"]]
        self.assertEqual(aside, [False, True])
        # The variant that was only tried is newer, and it is not the video.
        self.assertEqual(self.latest(project), works[0]["job"])

        picked = self.do("pick_hook", project=project, hook="hook-a")
        self.assertEqual(picked["title"], "hook-a")
        self.assertEqual(seen(), {"hook": works[1]["job"], "hook-a": works[0]["job"]})
        self.assertEqual(self.latest(project), works[1]["job"])

    def test_a_version_of_another_story_is_not_compared(self):
        project = self.planned()
        self.do("render_hooks", project=project, hooks=["hook-a"], wait=True)
        self.assertEqual(len(self.studio("versions", project=project)["versions"]), 1)
        plan = a_plan()
        plan["scenes"][1]["voice"] = "It packs any folder, in one go."
        self.do("set_plan", project=project, plan=plan)
        self.assertEqual(self.studio("versions", project=project)["versions"], [])

    def test_what_cannot_be_compared_is_said_before_anything_starts(self):
        for plan, hooks, word in ((a_plan(hook_variants=None), None, "one opening"),
                                  (a_plan(), ["hook", "z"], "no opening 'z'")):
            if not plan["hook_variants"]:
                del plan["hook_variants"]
            project = self.planned(plan)
            status, data = self.ask("POST", "/api/render_hooks", dict(
                {"project": project}, **({"hooks": hooks} if hooks else {})))
            self.assertGreaterEqual(status, 400)
            self.assertTrue(re.search(word, data["error"]["message"]), data)
            self.assertEqual(self.do("get_project", project=project)["outputs"], [])


if __name__ == "__main__":
    unittest.main()
