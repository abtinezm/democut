"""The tools that film the Studio and make DemoCut's own video."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import meta_demo  # noqa: E402
import record_studio  # noqa: E402

from democut.plan import EditPlan  # noqa: E402

MARKS = {name: {"at": at} for name, at in (
    ("drop", 1.1), ("dropped", 2.8), ("proposed", 7.7), ("commented", 18.9), ("clicked-accentflash", 24.8),
    ("accentflash", 28.3), ("basepaper", 32.1), ("done", 50.7))}


class RecordingTests(unittest.TestCase):
    def test_a_cut_takes_its_time_out_and_nothing_else(self):
        frames = [(0.0, "a"), (1.0, "b"), (2.0, "c"), (3.0, "d"), (6.0, "e")]
        self.assertEqual(record_studio.without(frames, [(1.5, 4.5)]),
                         [(0.0, "a"), (1.0, "b"), (1.5, "d"), (3.0, "e")])

    def test_two_cuts_add_up(self):
        frames = [(float(at), str(at)) for at in range(10)]
        kept = record_studio.without(frames, [(1.5, 3.5), (5.5, 7.5)])
        self.assertEqual(kept[-1], (5.0, "9"))
        self.assertEqual([at for at, _ in kept], sorted(at for at, _ in kept))


class TranscriptTests(unittest.TestCase):
    def test_a_conversation_is_told_without_folders(self):
        folder = "/home/somebody/private/studio-session.mp4"
        told = meta_demo.transcript("Crée un projet.", [
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "1", "name": "mcp__democut__add_inputs",
                 "input": {"project": "meta-demo", "paths": [folder]}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "1", "content": json.dumps({"added": [
                    {"name": "studio-session.mp4",
                     "media": {"width": 1440, "height": 900, "duration": 55.9}}]})}]}},
            {"type": "result"}])
        self.assertNotIn("private", told)
        self.assertIn("add_inputs      studio-session.mp4", told)
        self.assertIn("   add_inputs: studio-session.mp4, 1440x900, 55.9 s", told)

    def test_the_card_says_where_calls_are_left_out(self):
        said = "\n".join(("$ claude -p", "> Crée un projet.", "create_project  meta-demo", "   create_project: done",
                          "get_plan_schema ", "set_plan        5 scenes", "   set_plan: refused",
                          "set_plan        1 | 6 scenes", "Le plan contient 6 scenes."))
        self.assertEqual(meta_demo.excerpt(said),
                         [["create_project", "meta-demo"], ["[...]", ""], ["set_plan", "6 scenes"]])

    def test_the_kept_transcript_names_no_account(self):
        said = (ROOT / "demo" / "mcp-session.txt").read_text(encoding="utf-8")
        for given in ("/Users/", "/home/", "\\Users\\", "@"):
            self.assertNotIn(given, said)
        self.assertEqual(meta_demo.excerpt(said)[0], ["create_project", "meta-demo"])


class PlanTests(unittest.TestCase):
    def test_every_shot_stays_inside_the_recording(self):
        plan = meta_demo.refined(MARKS, "studio-session", "mcp-session")
        shots = [scene for scene in plan["scenes"] if scene["type"] == "capture"]
        self.assertEqual(len(shots), 10)
        for shot in shots:
            self.assertLess(shot["in"], shot["out"], shot["id"])
            area = shot["zoom"]
            self.assertLessEqual(area["x"] + area["w"], record_studio.SIZE[0], shot["id"])
            self.assertLessEqual(area["y"] + area["h"], record_studio.SIZE[1], shot["id"])

    def test_the_shipped_plan_is_the_one_the_tool_writes(self):
        shipped = json.loads((ROOT / "demo" / "edit-plan.json").read_text(encoding="utf-8"))
        made = meta_demo.refined(MARKS, "../rushes/studio-session.mp4", "assets/mcp-session.png")
        self.assertEqual([scene["id"] for scene in shipped["scenes"]], [scene["id"] for scene in made["scenes"]])
        self.assertEqual(shipped["style"], made["style"])
        # The recording and the card are made on the owner's machine and never committed.
        with mock.patch("democut.plan.Path.is_file", return_value=True):
            EditPlan(shipped, base_dir=str(ROOT / "demo"))


if __name__ == "__main__":
    unittest.main()
