"""The notebook: figures copied by hand, and what a few videos may not say."""

from __future__ import annotations

import datetime
import json
import unittest

from democut import operations, results, results_ops, studio_api
from democut.project import ProjectError
from tests.test_clients import finished
from tests.test_openings import a_plan
from tests.test_series import _Store

NOW = datetime.datetime.now(datetime.timezone.utc)


def ago(**time) -> str:
    return (NOW - datetime.timedelta(**time)).strftime("%Y-%m-%dT%H:%M:%SZ")


def week(views, **more):
    return dict({"views": views, "reactions": None, "watched": None}, **more)


class WhatFewVideosSay(unittest.TestCase):
    def test_nothing_under_five_on_each_side(self):
        groups = {"manga": [week(900)] * 5, "riso-zine": [week(10)] * 4}
        self.assertIsNone(results.finding(groups))
        self.assertEqual(results._group("riso-zine", groups["riso-zine"]), {
            "value": "riso-zine", "videos": 4, "enough": False, "views": None,
            "reactions": None, "watched": None})

    def test_a_clear_lead_gives_its_counts(self):
        said = results.finding({"manga": [week(v) for v in (500, 700, 900, 400, 800)],
                                "riso-zine": [week(v) for v in (100, 300, 200, 450, 250, 90)],
                                "blueprint": [week(9999)]})
        self.assertEqual((said["best"], said["videos"], said["others"], said["clear"]),
                         ("manga", 5, 6, True))
        self.assertGreater(said["share"], 0.9)

    def test_one_lucky_video_is_not_a_lead(self):
        said = results.finding({"manga": [week(v) for v in (100, 210, 220, 90, 50000)],
                                "riso-zine": [week(v) for v in (200, 205, 215, 95, 110)]})
        self.assertFalse(said["clear"])
        self.assertFalse(results.finding({"a": [week(7)] * 5, "b": [week(7)] * 5})["clear"])

    def test_the_median_needs_as_many_figures(self):
        weeks = [week(10, watched=0.5)] * 4 + [week(10)]
        self.assertIsNone(results._group("x", weeks)["watched"])
        self.assertEqual(results._group("x", weeks + [week(10, watched=0.7)])["watched"], 0.5)

    def test_first_words_and_lengths(self):
        self.assertEqual(results.opening({"voice": "Tu connais ?"}), "question")
        self.assertEqual(results.opening({"voice": "Ripgrep.", "headline": "12 secondes"}),
                         "number")
        self.assertEqual(results.opening({"voice": "Ne le cache plus."}), "statement")
        self.assertEqual([results.length(value) for value in (19.9, 20, 44, 60)],
                         ["under 20 s", "20 to 30 s", "30 to 45 s", "60 s and more"])


class TheNotebook(_Store):
    def online(self, name="Box", platform="tiktok", at=None, **plan):
        """A finished video that was posted, as a real render leaves it."""
        project = self.app.store.open(self.written(name, **plan))
        made = dict(project.plan(), style=plan.get("style", {}), total_duration=24.0, rendered_with={"voice": {
            "available": True, "selection": {"engine": "pocket", "voice": "javert"}}})
        finished(project, 1, made)
        self.do("mark_posted", project=project.id, platform=platform, at=at or ago(days=7))
        return project.id

    def test_the_mark_is_found_and_corrected(self):
        box = self.online(at=ago(hours=26))
        self.assertEqual(self.do("results_summary")["posts"][0]["due"], "24h")
        self.do("log_result", project=box, platform="tiktok", views=1200, likes=60)
        done = self.do("log_result", project=box, platform="tiktok", views=1300, likes=60,
                       comments=5, average_seconds=12)
        self.assertEqual([(item["mark"], item["views"]) for item in done["figures"]],
                         [("24h", 1300)])
        self.assertEqual((done["figures"][0]["reactions"], done["figures"][0]["watched"]),
                         (0.05, 0.5))
        self.assertEqual(done["notes"], [])
        self.assertIsNone(self.do("results_summary")["posts"][0]["due"])

    def test_what_the_video_was_made_of(self):
        self.online(voice={"engine": "auto", "name": "auto"})
        made = self.do("results_summary")["posts"][0]["made_of"]
        self.assertEqual((made["length"], made["voice"], made["seconds"]),
                         ("20 to 30 s", "synthetic", 24.0))
        self.assertIn(made["shows"], ("title", "capture", "terminal", "artifact", "split"))
        self.assertTrue(made["hook"])

    def test_figures_read_too_late_are_kept_aside(self):
        box = self.online(at=ago(days=20))
        self.assertIn("20 days", self.refused("log_result", project=box, platform="tiktok",
                                              views=10))
        done = self.do("log_result", project=box, platform="tiktok", views=10, mark="7d")
        self.assertIn("left out of the 7d comparisons", done["notes"][0])
        summary = self.do("results_summary")
        self.assertEqual(summary["comparisons"], [])
        self.assertEqual(summary["coverage"], {"posts": 1, "old": 1, "read": 1})
        # Read then, written down now: the date says so.
        done = self.do("log_result", project=box, platform="tiktok", views=10,
                       at=ago(days=13)[:16])
        self.assertEqual((done["notes"], done["figures"][0]["mark"]), ([], "7d"))

    def test_slips_are_told_and_kept(self):
        box = self.online(at=ago(days=7))
        self.do("log_result", project=box, platform="tiktok", views=500, at=ago(days=6)[:16])
        notes = self.do("log_result", project=box, platform="tiktok", views=50, likes=80)["notes"]
        self.assertEqual(len(notes), 2)
        self.assertIn("more reactions than views", notes[0])

    def test_what_is_refused(self):
        box = self.online()
        self.assertIn("not marked as online", self.refused(
            "log_result", project=box, platform="shorts", views=1))
        self.assertIn("views", self.refused("log_result", project=box, platform="tiktok",
                                            likes=1))
        self.assertIn("not online yet", self.refused(
            "log_result", project=box, platform="tiktok", views=1, at=ago(days=9)[:16]))
        for wrong in (-1, 1.5, True, "many"):
            self.refused("log_result", project=box, platform="tiktok", views=wrong)
        self.refused("log_result", project=box, platform="tiktok", mark="7d", forget=True)

    def test_forgotten_or_offline(self):
        box = self.online()
        self.do("log_result", project=box, platform="tiktok", views=5)
        self.do("mark_posted", project=box, platform="tiktok", online=False)
        self.assertEqual(self.do("results_summary")["posts"], [])
        self.do("mark_posted", project=box, platform="tiktok", at=ago(days=7))
        self.assertEqual(self.do("results_summary")["posts"][0]["figures"][0]["views"], 5)
        done = self.do("log_result", project=box, platform="tiktok", mark="7d", forget=True)
        self.assertEqual(done["figures"], [])

    def test_a_look_nobody_chose_is_still_a_look(self):
        plain, old = self.online("Plain", preset="democut"), self.online("Old")
        project = self.app.store.open(old)
        (project.folder / project.data["outputs"][0]["folder"] / "render-report.json").write_text(
            '{"style": {"knobs": {"look": "manga"}}}', encoding="utf-8")
        looks = {item["project"]: item["made_of"]["look"]
                 for item in self.do("results_summary")["posts"]}
        self.assertEqual(looks, {plain: "riso-zine", old: "manga"})

    def test_ten_videos_make_one_comparison(self):
        for number in range(10):
            box = self.online("Box %d" % number, style={
                "look": "manga" if number % 2 else "blueprint"})
            self.do("log_result", project=box, platform="tiktok",
                    views=1000 + number if number % 2 else 100 + number)
        self.do("mark_posted", project="box-1", platform="shorts", at=ago(days=7))
        self.do("log_result", project="box-1", platform="shorts", views=5)
        client = self.do("save_client", name="Acme")["client"]["id"]
        self.do("set_client", project="box-9", client=client)
        told = {(item["platform"], item["side"]): item
                for item in self.do("results_summary")["comparisons"]}
        look = told["tiktok", "look"]
        self.assertEqual([(one["value"], one["videos"], one["enough"])
                          for one in look["groups"]],
                         [("blueprint", 5, True), ("manga", 4, False)])
        self.assertIsNone(look["finding"])          # box-9 belongs to the client's audience
        self.do("set_client", project="box-9", client=None)
        told = {(item["platform"], item["side"]): item
                for item in self.do("results_summary")["comparisons"]}
        self.assertEqual(told["tiktok", "look"]["finding"], {
            "best": "manga", "share": 1.0, "clear": True, "videos": 5, "others": 5})
        self.assertIsNone(told["shorts", "look"]["finding"])
        self.assertIsNone(told["tiktok", "length"]["finding"])      # one group only

    def test_a_render_that_went_away(self):
        box = self.online()
        project = self.app.store.open(box)
        (project.folder / project.data["outputs"][0]["folder"] / "edit-plan.json").unlink()
        self.do("log_result", project=box, platform="tiktok", views=5)
        summary = self.do("results_summary")
        self.assertEqual((summary["posts"][0]["made_of"], summary["comparisons"]), ({}, []))

    def test_a_decision_a_month(self):
        tell = lambda **given: studio_api.run(self.app, "decide", given)["decisions"]
        tell(month="2026-11", text="Plus de questions")
        self.assertEqual(tell(month="2026-12", text=" Tout  en manga "), [
            {"month": "2026-12", "text": "Tout en manga"},
            {"month": "2026-11", "text": "Plus de questions"}])
        self.assertEqual(self.do("results_summary")["decisions"][0]["month"], "2026-12")
        self.assertEqual(len(tell(month="2026-12", text="")), 1)
        with self.assertRaises(ProjectError):
            tell(month="2026-12", text="x" * 501)
        self.assertEqual([item.id for item in self.app.store.list()], [])
        (self.app.store.root / results.FILE).write_text("[1]", encoding="utf-8")
        self.assertEqual(results.decisions(self.app.store.root), [])

    def test_it_fits_its_schema(self):
        from democut import jsonschema

        box = self.online()
        done = self.do("log_result", project=box, platform="tiktok", views=5)
        for name, data in (("log_result", done), ("results_summary",
                                                  self.do("results_summary"))):
            self.assertEqual(jsonschema.problems(json.loads(json.dumps(data)),
                                                 operations.OPERATIONS[name].output), [])
        self.assertTrue(operations.OPERATIONS["results_summary"].reads)
        self.assertEqual(results_ops.MARK["enum"], ["24h", "7d"])


if __name__ == "__main__":
    unittest.main()
