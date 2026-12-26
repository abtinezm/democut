"""Posting by hand: what is pasted, what is ticked, and what the kit must never claim."""

from __future__ import annotations

import json
import unittest

from democut import platforms, post, qa
from democut import text as text_module
from democut.operations import OPERATIONS
from democut.plan import EditPlan, PlanError
from democut.project import ProjectError
from democut.publish_ops import _moment
from tests.helpers import TempDirCase, minimal_plan, requires_ffmpeg
from tests.test_clients import finished
from tests.test_studio import _Studio

CAPTIONS = ["Git worktree en deux mots.", "Les worktrees de Git : git worktree.", "git worktree !"]


def steps(platform, language="en", **facts):
    known = dict({"voice": "synthetic", "promotes": "nothing", "client": False,
                  "approved": False, "bio": False}, **facts)
    return {step["id"]: step["need"] for step in platforms.steps(platform, known, language)}


class Rules(unittest.TestCase):
    def test_an_address_belongs_to_one_platform(self):
        for name, url, wanted in (
                ("tiktok", "https://www.tiktok.com/@me/video/1", True),
                ("tiktok", "https://vm.tiktok.com/x", True),
                ("shorts", "https://youtu.be/x", True),
                ("shorts", "https://www.tiktok.com/x", False),
                ("tiktok", "http://www.tiktok.com/x", False),
                ("tiktok", "https://tiktok.com.evil.example/x", False),
                ("tiktok", "https://nottiktok.com/x", False),
                ("tiktok", "javascript:alert(1)", False)):
            self.assertEqual(platforms.belongs(name, url), wanted, url)

    def test_instagram_wants_its_label_on_a_voice_that_sounds_real(self):
        self.assertEqual(steps("reels")["ai"], platforms.MUST)
        self.assertEqual(steps("tiktok")["ai"], platforms.ADVICE)
        self.assertEqual(steps("tiktok", voice="cloned")["ai"], platforms.MUST)
        for name in platforms.PLATFORMS:
            self.assertNotIn("ai", steps(name, voice="recorded"))
            self.assertIn("ai", steps(name, voice="supplied"))

    def test_an_advert_is_declared_and_the_unknown_is_asked(self):
        for name in platforms.PLATFORMS:
            self.assertEqual(steps(name, promotes=None)["sort"], platforms.MUST)
            self.assertEqual(steps(name, promotes="paid")["paid"], platforms.MUST)
            self.assertFalse({"sort", "paid", "brand"} & set(steps(name)))
        self.assertIn("sound", steps("tiktok", promotes="own"))
        self.assertNotIn("sound", steps("tiktok"))

    def test_a_client_approves_first(self):
        waiting = platforms.steps("tiktok", {"voice": "none", "promotes": "paid", "client": True,
                                             "approved": False, "bio": True}, "fr")
        self.assertEqual(waiting[0]["id"], "approval")
        self.assertNotIn("approval", steps("tiktok", client=True, approved=True))
        self.assertEqual([step["need"] for step in waiting],
                         sorted((step["need"] for step in waiting), reverse=True))

    def test_every_rule_with_a_page_names_a_real_address(self):
        for row in platforms._STEPS:
            self.assertTrue(not row[-1] or row[-1].startswith("https://"), row[0])
            self.assertTrue(set(row[1]) <= set(platforms.PLATFORMS))

    def test_a_keyword_is_found_whatever_its_case_accents_or_plural(self):
        for said in ("Les Git Worktrees", "GIT WORKTREE.", "git  worktree"):
            self.assertTrue(text_module.mentions("git worktree", said), said)
        self.assertTrue(text_module.mentions("démo", "une DEMO"))
        for said in ("git worktreeless", "worktree git", ""):
            self.assertFalse(text_module.mentions("git worktree", said), said)


class Words(TempDirCase):
    def plan(self, **changes):
        source = self.tmp + "/fixture.mp4"
        open(source, "wb").close()
        return EditPlan(minimal_plan("fixture.mp4", **changes), base_dir=self.tmp)

    def test_the_mention_opens_the_text_and_is_never_a_hashtag(self):
        plan = self.plan(language="fr", keyword="git worktree", post={"captions": CAPTIONS})
        kit = post.draft(plan)
        made = platforms.texts(plan, kit, ["Voix : X, CC BY 4.0"], "own", 2)
        for name in platforms.PLATFORMS:
            self.assertTrue(made[name]["text"].startswith("Publicité\n" + CAPTIONS[1]))
            self.assertTrue(made[name]["text"].endswith("CC BY 4.0"))
            self.assertNotIn("#publicit", made[name]["text"].lower())
        self.assertTrue(made["shorts"]["title"].startswith("Publicité · git worktree"))
        self.assertEqual(made["tiktok"]["title"], "")
        for promotes in ("nothing", None):
            self.assertNotIn("Publicité", platforms.texts(plan, kit, [], promotes)["tiktok"]["text"])

    def test_a_title_fits_youtube(self):
        plan = self.plan(keyword="git worktree", post={"title": "x" * 80})
        self.assertLessEqual(len(platforms.texts(plan, post.draft(plan), [], "paid")
                                 ["shorts"]["title"]), platforms.MAX_TITLE)
        plan.scenes[0].title = "word " * 40
        self.assertLessEqual(len(platforms.title(plan, {"keyword": "git"})), 80)

    def test_the_keyword_leads_the_hashtags_it_has_to_make_up(self):
        tags = post.draft(self.plan(keyword="Git worktree"))["hashtags"]
        self.assertEqual((tags[0], len(tags)), ("#gitworktree", 5))

    def test_mistakes_in_the_plan_are_told(self):
        for changes, word in (({"keyword": "x" * 41}, "keyword"), ({"keyword": 3}, "keyword"),
                              ({"post": {"title": "x" * 81}}, "post.title"),
                              ({"post": {"promotes": "maybe"}}, "post.promotes")):
            with self.assertRaises(PlanError) as caught:
                self.plan(**changes)
            self.assertIn(word, str(caught.exception))

    def test_quality_control_says_where_the_keyword_is_missing(self):
        data = self.plan(keyword="git worktree", post={"captions": CAPTIONS}).to_dict()
        report = qa.Report("final.mp4")
        qa._check_keyword(report, data)
        self.assertEqual(report.checks[-1].status, qa.REVIEW)
        self.assertIn("the voice, the picture", report.checks[-1].detail)
        data["scenes"][0].update(voice="Le git worktree.", headline="Git Worktree")
        qa._check_keyword(report, data)
        self.assertEqual(report.checks[-1].status, qa.PASS)
        before = len(report.checks)
        qa._check_keyword(report, dict(data, keyword=""))
        self.assertEqual(len(report.checks), before)

    def test_the_draft_has_a_part_for_each_platform(self):
        from pathlib import Path
        target = Path(self.tmp) / "post.md"
        post.write(self.plan(language="en"), target, [])
        written = target.read_text(encoding="utf-8")
        for platform in platforms.PLATFORMS.values():
            self.assertIn("## %s\n\nUpload page: %s" % (platform["name"], platform["upload"]),
                          written)
        self.assertIn("- [ ] Say whether this video promotes something", written)


class Dates(unittest.TestCase):
    def test_one_form_and_never_the_future(self):
        self.assertEqual(_moment("2026-05-12T18:30+02:00"), "2026-05-12T16:30:00Z")
        self.assertEqual(_moment("2026-05-12T18:30:00Z"), "2026-05-12T18:30:00Z")
        self.assertRegex(_moment("2026-05-12"), r"^2026-05-1[12]T\d\d:\d\d:00Z$")
        for said in ("2999-01-01", "2026-02-31"):
            with self.assertRaises(ProjectError):
                _moment(said)


@requires_ffmpeg
class TheKit(_Studio):
    def setUp(self):
        super().setUp()
        self.name = self.do("create_project", name="Box")["id"]
        plan = dict(self.written(self.name), language="fr")
        self.project = self.app.store.open(self.name)
        self.job = finished(self.project, plan=plan, captions=CAPTIONS, credits=["Voix : X"])

    def kit(self, **given):
        return self.do("publishing_kit", project=self.name, **given)

    def platform(self, name, **given):
        return next(item for item in self.kit(**given)["platforms"] if item["id"] == name)

    def change(self, **keys):
        plan = dict(self.do("get_plan", project=self.name)["plan"], **keys)
        self.do("set_plan", project=self.name, plan=plan)

    def test_words_change_without_a_new_render_and_scenes_do_not(self):
        self.change(keyword="git worktree", post={"captions": CAPTIONS})
        kit = self.kit(caption=3)
        self.assertEqual((kit["captions"], kit["keyword"]), (CAPTIONS, "git worktree"))
        self.assertIn(CAPTIONS[2], kit["platforms"][0]["text"])
        self.assertIn("Voix : X", kit["platforms"][0]["text"])
        self.assertEqual(kit["keyword_missing"], ["voice", "screen"])
        self.assertFalse(kit["cut_changed"])
        plan = self.do("get_plan", project=self.name)["plan"]
        plan["scenes"][0]["voice"] = "Autre chose."
        self.do("set_plan", project=self.name, plan=plan)
        self.assertTrue(self.kit()["cut_changed"])

    def test_what_it_promotes_is_the_users_to_say(self):
        self.assertIsNone(self.kit()["promotes"])
        self.change(post={"promotes": "nothing"})
        self.assertIsNone(self.kit()["promotes"], "a plan is written by a model")
        self.do("update_project", project=self.name, promotes="own")
        self.assertTrue(self.platform("reels")["text"].startswith("Publicité\n"))
        self.project.read()
        self.assertEqual(self.project.compile(self.project.plan())["post"]["promotes"], "own")
        self.do("update_project", project=self.name, promotes=None)
        client = self.do("save_client", name="Acme")["client"]["id"]
        self.do("set_client", project=self.name, client=client)
        self.assertEqual(self.kit()["promotes"], "paid")
        self.assertEqual(self.platform("tiktok")["steps"][0]["id"], "approval")
        self.do("import_feedback", project=self.name, job=self.job, text="ok pour moi")
        self.assertNotIn("approval", [step["id"] for step in self.platform("tiktok")["steps"]])

    def test_boxes_stay_ticked(self):
        def done():
            return [step["id"] for step in self.platform("tiktok")["steps"] if step["done"]]
        box = dict(project=self.name, job=self.job, platform="tiktok", step="cover")
        for _ in range(2):
            self.studio("tick", done=True, **box)
        self.assertEqual(done(), ["cover"])
        self.studio("tick", done=False, **box)
        self.assertEqual(done(), [])

    def test_being_online_is_a_note(self):
        url = "https://www.tiktok.com/@me/video/1"
        for _ in range(2):
            posted = self.do("mark_posted", project=self.name, platform="tiktok", url=url,
                             at="2026-05-12T18:30:00Z")["posted"]
        self.assertEqual(posted, [{"job": self.job, "platform": "tiktok", "url": url,
                                   "at": "2026-05-12T18:30:00Z"}])
        self.assertEqual(self.platform("tiktok")["posted"], posted[0])
        self.assertIsNone(self.platform("reels")["posted"])
        status, data = self.ask("POST", "/api/mark_posted", {
            "project": self.name, "platform": "shorts", "url": url})
        self.assertEqual(status, 400, data)
        self.assertIn("YouTube Shorts", json.dumps(data))
        self.assertEqual(self.do("mark_posted", project=self.name, platform="tiktok",
                                 online=False)["posted"], [])

    def test_a_text_too_long_is_said(self):
        self.change(post={"captions": ["x" * 2300] + CAPTIONS[1:]})
        self.assertIn("Instagram Reels", " ".join(self.kit()["notes"]))

    def test_nothing_says_that_democut_posts(self):
        self.assertTrue(OPERATIONS["publishing_kit"].reads)
        self.assertIn("nothing is posted", OPERATIONS["mark_posted"].description)


if __name__ == "__main__":
    unittest.main()
