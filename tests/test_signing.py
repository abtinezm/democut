"""Whose mark ends the user's own videos, and the line that names DemoCut or does not."""

from __future__ import annotations

import json
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from democut import __version__, clients, post, signing
from democut.operations import OPERATIONS
from democut.project import ProjectError
from tests.helpers import requires_ffmpeg
from tests.test_clients import finished
from tests.test_project import _Case as _Projects
from tests.test_studio import _Studio


class Signatures(_Projects):
    def setUp(self):
        super().setUp()
        self.clients = clients.Clients(self.store.root)

    def brand(self, **given):
        return self.clients.save(dict({"name": "Moi", "mine": True, "accent": "#0A7F5A"}, **given))

    def test_nobody_has_to_choose(self):
        self.assertEqual(self.project.signing(), signing.DEFAULT)
        self.assertIsNone(self.project.end_card())

    def test_neutral_leaves_no_mark(self):
        self.project.set_signature({"signature": "neutral"})
        self.assertEqual(self.store.open(self.project.id).end_card(), {"signature": "neutral"})

    def test_the_link_is_another_one_or_none(self):
        self.project.set_signature({"link": "moi.be"})
        self.assertEqual(self.project.end_card(), {"signature": "democut", "link": "moi.be"})
        self.project.set_signature({"signature": "neutral", "link": ""})
        self.assertEqual(self.project.end_card(), {"signature": "neutral", "link": ""})
        self.brand(link="marque.be")
        self.project.set_signature({"signature": "brand"})
        self.assertEqual(self.project.end_card()["link"], "marque.be")
        self.project.set_signature({"signature": "democut", "link": None})
        self.assertIsNone(self.project.end_card())

    def test_the_brand_brings_its_colour_and_takes_it_away(self):
        with self.assertRaises(ProjectError):
            self.project.set_signature({"signature": "brand"})
        self.brand(link="moi.be")
        self.project.set_signature({"signature": "brand"})
        self.assertEqual(self.project.end_card(),
                         {"signature": "brand", "name": "Moi", "link": "moi.be"})
        self.assertEqual(self.project.data["style"]["accent"], "#0A7F5A")
        self.project.set_signature({"signature": "neutral"})
        self.assertNotIn("accent", self.project.data["style"])

    def test_a_colour_somebody_chose_stays(self):
        self.brand()
        with self.project.editing() as data:
            data["style"]["accent"] = "#F05133"
        self.project.set_signature({"signature": "brand"})
        self.assertEqual(self.project.data["style"]["accent"], "#F05133")

    def test_a_client_comes_first_and_is_never_told_of_democut(self):
        self.clients.save({"name": "Acme"})
        self.project.set_signature({"signature": "neutral", "credit": True})
        self.project.set_client("acme")
        self.assertEqual(self.project.signing(), dict(signing.DEFAULT, signature="brand"))
        self.assertEqual(self.project.end_card()["name"], "Acme")
        self.project.set_client(None)
        self.assertEqual(self.project.signing(),
                         {"signature": "neutral", "credit": True, "link": None})

    def test_the_users_brand_is_nobodys_client(self):
        self.brand()
        with self.assertRaises(ProjectError):
            self.project.set_client("moi")          # it would count as paid
        with self.assertRaises(ProjectError):
            self.brand(name="Encore moi")
        self.clients.save({"name": "Acme"})
        with self.assertRaises(ProjectError):
            self.clients.save({"mine": True}, "acme")

    def test_a_brand_that_went_away_leaves_no_mark(self):
        self.brand()
        self.project.set_signature({"signature": "brand"})
        self.clients.remove("moi")
        self.assertEqual(self.project.end_card(), {"signature": "neutral"})

    def test_a_habit_is_for_the_projects_to_come(self):
        with self.assertRaises(ProjectError):
            signing.keep_habit(self.store.root, {"signature": "brand"})
        self.brand()
        signing.keep_habit(self.store.root, {"signature": "brand"})
        self.assertEqual(signing.keep_habit(self.store.root, {"credit": True}),
                         {"signature": "brand", "credit": True, "link": None})
        fresh = self.store.create("Suivant")
        self.assertEqual(fresh.signing(), {"signature": "brand", "credit": True, "link": None})
        self.assertEqual(fresh.data["style"]["accent"], "#0A7F5A")
        self.assertEqual(self.project.signing(), signing.DEFAULT)
        self.clients.remove("moi")
        self.assertEqual(self.store.create("Encore").signing(), signing.DEFAULT)

    def test_a_broken_habit_is_the_usual_one(self):
        for said in ("", "[]", '{"signature": "x", "credit": 1}'):
            (self.store.root / signing.FILE).write_text(said, encoding="utf-8")
            self.assertEqual(signing.habit(self.store.root), signing.DEFAULT)


class Words(unittest.TestCase):
    def test_the_plan_says_yes_or_no(self):
        problems = []
        self.assertEqual(post.parse({"credit": True}, problems), {"credit": True})
        self.assertEqual(post.parse({"credit": False}, problems), {})
        self.assertEqual(problems, [])
        post.parse({"credit": "yes"}, problems)
        self.assertIn("post.credit", problems[0])

    def test_a_badge_is_drawn_and_linked(self):
        for tongue, words in signing.BADGE.items():
            made = signing.badge(tongue)
            self.assertEqual(made["markdown"], "![%s](democut-badge.svg)" % words)
            drawn = ElementTree.fromstring(Path(made["file"]).read_text(encoding="utf-8"))
            self.assertEqual(drawn.get("aria-label"), words)
            self.assertNotIn("<text", Path(made["file"]).read_text(encoding="utf-8"))
        self.assertEqual(signing.badge("de", "https://youtu.be/x")["markdown"],
                         "[![Demo made with DemoCut](democut-badge.svg)](https://youtu.be/x)")


@requires_ffmpeg
class Asked(_Studio):
    def setUp(self):
        self.id = self.project()
        self.box = self.app.store.open(self.id)

    def rendered(self):
        self.plan = dict(self.written(self.id), language="fr")
        return finished(self.box, 1, self.plan)

    def tearDown(self):
        self.do("set_signature", signature="democut", credit=False)
        for project in self.app.store.list():
            self.do("set_client", project=project.id, client=None)
            self.do("set_signature", project=project.id, signature="democut")
        for item in self.do("list_clients")["clients"]:
            self.do("remove_client", client=item["id"])

    def test_the_credit_is_live_and_off_until_asked(self):
        self.rendered()
        said = lambda: self.do("publishing_kit", project=self.id)["platforms"]
        for item in said():
            self.assertNotIn("DemoCut", item["text"])
        self.do("set_signature", project=self.id, credit=True)
        for item in said():
            self.assertTrue(item["text"].endswith(signing.THANKS["fr"]), item["text"])
        acme = self.do("save_client", name="Acme")["client"]["id"]
        self.do("set_client", project=self.id, client=acme)
        kit = self.do("publishing_kit", project=self.id)
        self.assertNotIn("DemoCut", json.dumps(kit["platforms"]))
        self.assertIsNone(kit["badge"])
        notes = self.do("set_signature", project=self.id, credit=True)["notes"]
        self.assertIn("for client acme", notes[0])

    def test_a_badge_opens_the_video_once_it_is_online(self):
        self.rendered()
        self.do("mark_posted", project=self.id, platform="shorts", url="https://youtu.be/abc")
        badge = self.do("publishing_kit", project=self.id)["badge"]
        self.assertTrue(badge["markdown"].endswith("(https://youtu.be/abc)"))
        self.assertIn("<svg", self.studio("badge", language="fr")["svg"])

    def test_a_video_is_only_stale_when_its_mark_changed(self):
        self.rendered()
        seen = lambda: self.studio("result", project=self.id)
        self.assertEqual((seen()["signature"], seen()["resign"]), ("DemoCut", False))
        self.do("set_signature", project=self.id, signature="neutral")
        self.assertTrue(seen()["resign"])
        finished(self.box, 2, dict(self.plan, end_card={"signature": "neutral"}))
        self.assertEqual((seen()["signature"], seen()["resign"]), ("", False))

    def test_a_brand_in_use_is_not_removed(self):
        made = self.studio("save_client", name="Moi", mine=True)["client"]
        self.assertTrue(made["mine"])
        self.do("set_signature", project=self.id, signature="brand")
        self.do("set_signature", signature="brand")
        self.assertEqual(self.studio("signing")["signature"], "brand")
        self.assertEqual(self.do("list_clients")["clients"][0]["projects"], [self.id])
        said = self.ask("POST", "/api/remove_client", {"client": made["id"]})[1]["error"]
        self.assertIn("the next videos", said["message"])

    def test_the_plan_cannot_say_it(self):
        self.written(self.id)
        plan = self.do("get_plan", project=self.id)["plan"]
        plan["post"] = {"credit": True, "promotes": "nothing"}
        plan["end_card"] = {"signature": "neutral"}
        self.do("set_plan", project=self.id, plan=plan)
        box = self.app.store.open(self.id)
        built = box.compile(box.plan())
        self.assertNotIn("post", built)
        self.assertNotIn("end_card", built)

    def test_a_series_signs_like_its_model(self):
        self.do("set_signature", project=self.id, signature="neutral", credit=True, link="")
        made = self.do("create_series", name="Signés", like=self.id, episodes=[{"name": "Un"}])
        one = self.app.store.open(made["series"]["episodes"][0]["project"])
        self.assertEqual(one.signing(), {"signature": "neutral", "credit": True, "link": ""})

    def test_one_operation(self):
        self.assertTrue(OPERATIONS["set_signature"].repeats)


REGISTRY = Path(__file__).resolve().parents[1] / "docs" / "registry"


@unittest.skipUnless((REGISTRY / "server.json").is_file(), "the registry sheet is not part of this copy")
class TheRegistrySheet(unittest.TestCase):
    """Prepared, never sent: it still has to fit the registry's limits on that day."""

    def test_it_fits(self):
        folder = REGISTRY
        sheet = json.loads((folder / "server.json").read_text(encoding="utf-8"))
        self.assertRegex(sheet["name"], r"^[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+$")
        self.assertLessEqual(len(sheet["description"]), 100)
        self.assertLessEqual(len(sheet["title"]), 100)
        package = sheet["packages"][0]
        self.assertEqual({sheet["version"], package["version"]}, {__version__})
        self.assertIn(sheet["name"], (folder / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
