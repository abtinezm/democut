"""Videos made for somebody else: their brand, their review page, their answer."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import unittest
from pathlib import Path

from democut import cli, clients, endcard, ffmpeg, plan as plan_module, redact, review
from democut import platform_support as plat
from democut.operations import OPERATIONS
from democut.project import ProjectError
from tests.helpers import make_clip, make_image, minimal_plan, requires_ffmpeg
from tests.test_project import _Case as _Projects
from tests.test_studio import _Studio

PLAN = {"version": 1, "language": "fr", "scenes": [
    {"id": "a", "start_time": 0.0, "duration": 1.5, "voice": "Une *commande*."},
    {"id": "b", "start_time": 1.5, "duration": 1.5, "voice": "Et <c'est> fini."}]}


def cut_out(path, colour="white"):
    """A disc on nothing, as most logos are."""
    ffmpeg.ffmpeg(["-f", "lavfi", "-i", "color=%s:s=300x120" % colour, "-frames:v", "1", "-vf",
                   "format=rgba,geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':"
                   "a='if(lt(hypot(X-150,Y-60),50),255,0)'", "-update", "1", str(path)])
    return path


def finished(project, number=1, plan=PLAN, **kit):
    """A render as the queue leaves it, with a real clip for a video."""
    folder = project.folder / "outputs" / ("r%d" % number)
    (folder / "stills").mkdir(parents=True)
    make_clip(folder / "final.mp4", 360, 640, 3.0)
    make_image(folder / "cover.png", 360, 640)
    job = "%s.r%d" % (project.id, number)
    plat.write_text(folder / "edit-plan.json", json.dumps(plan))
    plat.write_text(folder / "post.json", json.dumps(dict(
        {"captions": ["Un texte."], "hashtags": ["#cli"], "voice": "synthetic"}, **kit)))
    plat.write_text(folder / "job.json", json.dumps({
        "job": job, "project": project.id, "state": "done", "progress": 1.0, "message": "done",
        "quality": "final", "engine": "motion", "revision": 1, "warnings": []}))
    with project.editing() as data:
        data["outputs"].append({"job": job, "folder": "outputs/r%d" % number, "quality": "final",
                                "engine": "motion", "revision": 1, "at": "2026-05-01T10:00:00Z"})
    return job


class EndCards(unittest.TestCase):
    def card(self, raw):
        problems = []
        return endcard.parse(raw, problems, "."), problems

    def test_without_one_democut_signs(self):
        self.assertEqual(self.card(None), (endcard.DEFAULT, []))

    def test_every_mistake_is_told(self):
        for raw, word in (([], "object"), ({"signature": "mine"}, "one of"), ({"size": 3}, "size"),
                          ({"signature": "brand"}, "name or a logo"), ({"name": "x" * 41}, "40"),
                          ({"logo": "a.svg"}, "PNG"), ({"logo": "gone.png"}, "not found")):
            self.assertIn(word, " ".join(self.card(raw)[1]), raw)

    def test_the_plate_is_what_the_logo_stands_out_on(self):
        clear, white, black = b"\0\0\0\0", b"\xff\xff\xff\xff", b"\0\0\0\xff"
        self.assertEqual(endcard.plate_for((clear + white) * 50), endcard.PLATE_DARK)
        self.assertEqual(endcard.plate_for((clear + black) * 50), endcard.PLATE_LIGHT)
        self.assertIsNone(endcard.plate_for(white * 100))

    def test_a_logo_keeps_its_shape_in_its_room(self):
        for width, height in ((800, 200), (200, 800), (300, 300)):
            facts = {"width": width, "height": height, "plate": endcard.PLATE_LIGHT}
            put = endcard.fitted(facts, 600, 300)
            self.assertLessEqual(put["w"], 600.001)
            self.assertLessEqual(put["h"], 300.001)
            inner = (put["w"] - 80) / (put["h"] - 80)
            self.assertAlmostEqual(inner, width / float(height), places=4)

    def test_the_line_and_the_edge_name_nobody_else(self):
        raw = minimal_plan("rush.mp4", language="fr")
        raw.pop("end_card", None)
        for card, link, edge in ((None, "Lien en bio", "DEMOCUT"),
                                 ({"signature": "neutral"}, "Lien en bio", ""),
                                 ({"signature": "brand", "name": "Acme", "link": "acme.com"},
                                  "acme.com", "ACME"),
                                 ({"signature": "brand", "name": "Acme", "link": ""}, "", "ACME")):
            plan = type("Plan", (), {"language": "fr", "end_card": self.card(card)[0]})
            self.assertEqual((endcard.link(plan), endcard.edge(plan)), (link, edge))


class Profiles(_Projects):
    def setUp(self):
        super().setUp()
        self.clients = clients.Clients(self.store.root)

    def test_what_is_not_given_stays(self):
        made = self.clients.save({"name": " Acme  Outils ", "accent": "#f05133", "link": "acme.be"})
        self.assertEqual((made["id"], made["name"], made["accent"]),
                         ("acme-outils", "Acme Outils", "#F05133"))
        changed = self.clients.save({"agreement": "email, 12 May 2026"}, "acme-outils")
        self.assertEqual((changed["link"], changed["agreement"]), ("acme.be", "email, 12 May 2026"))
        self.assertIsNone(self.clients.save({"accent": None}, "acme-outils")["accent"])

    def test_mistakes_change_nothing(self):
        self.clients.save({"name": "Acme"})
        for given, name in (({"name": ""}, None), ({"name": "Acme"}, None),
                            ({"accent": "red"}, "acme"), ({"link": "x" * 33}, "acme"),
                            ({"logo": str(self.folder / "gone.png")}, "acme"),
                            ({"link": "a.be"}, "../../x"), ({"link": "a.be"}, "nobody")):
            with self.assertRaises(ProjectError, msg=str(given)):
                self.clients.save(given, name)
        self.assertEqual(self.clients.names(), ["acme"])
        self.assertIsNone(self.clients.open("acme")["link"])

    def test_they_are_not_projects(self):
        self.clients.save({"name": "Acme"})
        self.assertEqual([project.id for project in self.store.list()], [self.project.id])

    def test_a_logo_that_is_not_a_picture_is_refused(self):
        for name, data in (("a.png", b"hello"), ("a.svg", b"<svg xmlns='x'></svg>"),
                           ("b.png", b"<svg xmlns='x'></svg>"), (".env", b"KEY=1")):
            path = self.write(name, data)
            with self.assertRaises(ProjectError):
                self.clients.save({"name": "Acme", "logo": str(path)})
        self.assertEqual(self.clients.names(), [])

    @requires_ffmpeg
    def test_a_logo_is_copied_with_its_transparency(self):
        source = cut_out(self.given / "logo.png")
        before = source.read_bytes()
        self.clients.save({"name": "Acme", "logo": str(source)})
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(endcard.logo_facts(self.clients.logo("acme")),
                         {"width": 300, "height": 120, "plate": endcard.PLATE_DARK})
        self.clients.save({"logo": None}, "acme")
        self.assertIsNone(self.clients.logo("acme"))

    def test_a_project_ends_on_its_client_whatever_the_plan_says(self):
        self.clients.save({"name": "Acme", "accent": "#0A7F5A", "link": "acme.be"})
        self.assertIsNone(self.project.end_card())
        self.project.set_client("acme")
        self.project.read()
        card = self.project.end_card()
        self.assertEqual((card["signature"], card["name"], card["link"]),
                         ("brand", "Acme", "acme.be"))
        self.assertEqual(self.project.data["style"]["accent"], "#0A7F5A")
        with self.assertRaises(ProjectError):
            self.project.set_client("nobody")
        self.project.set_client(None)
        self.assertIsNone(self.project.end_card())


class Answers(unittest.TestCase):
    def test_the_text_of_the_page(self):
        found = review.read("Retours sur « Box », version 3\nPar : Léa Roy\nDécision : à corriger\n"
                            "\n[0:07] Logo trop petit\n[général] Musique trop forte\n")
        self.assertEqual(found, (3, "Léa Roy", "changes",
                                 [(7.0, "Logo trop petit"), (None, "Musique trop forte")]))

    def test_a_mail_program_quotes_and_breaks_lines(self):
        found = review.read("> Feedback on \"Box\", version 12\r\n> By: Sam\r\n> Decision: approved"
                            "\r\n>\r\n> [0:07.5] The logo is\r\n> too small\r\n")
        self.assertEqual(found, (12, "Sam", "approved", [(7.5, "The logo is too small")]))

    def test_a_message_in_the_clients_own_words(self):
        found = review.read("Bonjour,\nLa voix va trop vite\n0:04 - le bouton est caché\n"
                            "- 1:02 : fin trop longue\nMerci !")
        self.assertEqual(found.notes, [(None, "La voix va trop vite"),
                                       (4.0, "le bouton est caché"), (62.0, "fin trop longue")])
        self.assertIsNone(found.decision)

    def test_an_approval_is_a_line_that_says_nothing_else(self):
        for said in ("Je valide cette version !", "ok pour moi", "Approved.", "Looks good to me"):
            self.assertEqual(review.read(said), (None, "", "approved", []), said)
        for said in ("ok pour moi, sauf la fin", "je ne valide pas", "not approved",
                     "Je valide si le logo change"):
            self.assertIsNone(review.read(said).decision, said)
            self.assertEqual(len(review.read(said).notes), 1, said)

    def test_a_decision_heading_does_not_make_a_conditional_approval_final(self):
        for said in ("Decision: approved if the logo changes", "Décision : valide sauf la fin",
                     "Decision: okay after corrections", "Decision: not approved"):
            self.assertEqual(review.read(said).decision, "changes", said)
        for said in ("Decision: approved", "Décision : validé", "Decision: OK"):
            self.assertEqual(review.read(said).decision, "approved", said)

    def test_a_date_or_an_accent(self):
        self.assertEqual(review.date("2026-05-01T10:00:00Z", "fr"), "1er mai 2026")
        self.assertEqual(review.date("2026-05-12T10:00:00Z", "en"), "May 12, 2026")
        self.assertEqual(review.deepened("#0A3D2A"), "#0A3D2A")
        self.assertNotEqual(review.deepened("#FFE14D"), "#FFE14D")


@requires_ffmpeg
class ForAClient(_Studio):
    def setUp(self):
        self.id = self.project()
        self.box = self.app.store.open(self.id)

    def client(self, name, **given):
        return self.do("save_client", name=name, **given)["client"]["id"]

    def test_from_the_profile_to_the_approval(self):
        logo = cut_out(self.folder / "logo.png")
        acme = self.client("Acme", logo=str(logo), accent="#0A7F5A")
        said = self.do("set_client", project=self.id, client=acme)
        self.assertEqual(said["project"]["client"], acme)
        self.assertIn(clients.NO_AGREEMENT, said["notes"])
        self.assertIn(self.id, self.do("list_clients")["clients"][0]["projects"])
        self.assertIn("used by", self.ask("POST", "/api/remove_client",
                                          {"client": acme})[1]["error"]["message"])

        job = finished(self.box, plan=dict(PLAN, end_card={"signature": "brand", "name": "Acme"}))
        page = self.do("review_page", project=self.id, contact="me@example.org")
        self.assertEqual((page["version"], page["notes"]), (1, []))
        text = Path(page["path"]).read_text(encoding="utf-8")
        self.assertNotIn("democut", text.lower().replace(self.id.lower(), ""))
        self.assertNotIn("{{", text)
        self.assertNotIn("http://", text.replace("http://www.w3.org", ""))
        for private in redact.home_prefixes() + [str(self.folder)]:
            self.assertNotIn(private, text)
        self.assertIn("&lt;c&#x27;est&gt; fini", text)
        self.assertIn("synthétique", text)

        answer = ("Version 1\nPar : Léa\nDécision : à corriger\n[0:02] Plus lent\n"
                  "[général] Bravo")
        first = self.do("import_feedback", project=self.id, text=answer)
        self.assertEqual([(note["text"], note.get("scene")) for note in first["added"]],
                         [("Plus lent", None), ("Bravo", None)])     # no plan in this project
        self.assertEqual((first["job"], first["by"], first["decision"]), (job, "Léa", "changes"))
        again = self.do("import_feedback", project=self.id, text=answer)
        self.assertEqual(again["added"], [])
        self.assertEqual(len(self.do("get_project", project=self.id)["reviews"]), 1)
        self.assertEqual(self.do("import_feedback", project=self.id,
                                 text="Je valide.")["decision"], "approved")
        self.do("set_client", project=self.id, client=None)
        self.do("remove_client", client=acme)

    def test_a_note_lands_on_its_scene(self):
        self.written(self.id)
        plan = self.do("get_plan", project=self.id)["plan"]
        ids = [scene["id"] for scene in plan["scenes"]][:2]
        finished(self.box, plan=dict(PLAN, scenes=[
            dict(scene, id=name) for scene, name in zip(PLAN["scenes"], ids)]))
        added = self.do("import_feedback", project=self.id, text="0:00 ici\n0:02 là")["added"]
        self.assertEqual([note["scene"] for note in added], ids)

    def test_repeated_changes_revoke_a_later_approval(self):
        from democut.publish_ops import approved

        job = finished(self.box)
        changes = "Version 1\nBy: Sam\nDecision: changes needed\n[0:01] Change the logo"
        for text in (changes, "Version 1\nBy: Sam\nDecision: approved", changes, changes):
            self.do("import_feedback", project=self.id, text=text)
        self.box.read()
        self.assertFalse(approved(self.box, job))
        self.assertEqual(len(self.box.data["reviews"]), 3)
        self.assertEqual(len(self.box.data["comments"]), 1)

    def test_feedback_for_another_version_cannot_approve_this_render(self):
        job = finished(self.box)
        status, _ = self.ask("POST", "/api/import_feedback", {
            "project": self.id, "job": job, "text": "Version 2\nDecision: approved"})
        self.assertEqual(status, 400)
        self.box.read()
        self.assertEqual(self.box.data.get("reviews", []), [])

    def test_a_video_made_before_the_client_is_told(self):
        finished(self.box)
        self.do("set_client", project=self.id, client=self.client("Late"))
        page = self.do("review_page", project=self.id)
        self.assertIn("still ends on DemoCut's mark", " ".join(page["notes"]))

    def test_what_cannot_be_done(self):
        for name, given, code in (("review_page", {}, "not_found"),
                                  ("import_feedback", {"text": "0:01 x"}, "not_found"),
                                  ("set_client", {"client": "nobody"}, "not_found")):
            status, data = self.ask("POST", "/api/" + name, dict(given, project=self.id))
            self.assertEqual(data["error"]["code"], code, name)
        finished(self.box)
        for name, given in (("review_page", {"contact": "x@y.z?bcc=all@y.z"}),
                            ("import_feedback", {"text": "Bonjour"}),
                            ("import_feedback", {"text": "[0:01] x", "job": self.id + ".r9"})):
            self.assertGreaterEqual(
                self.ask("POST", "/api/" + name, dict(given, project=self.id))[0], 400, given)

    def test_the_studio_sends_the_logo_itself(self):
        data = cut_out(self.folder / "own.png").read_bytes()
        address = "data:image/png;base64," + base64.b64encode(data).decode("ascii")
        made = self.studio("save_client", name="Page", logo=address)["client"]
        self.assertTrue(made["logo"])
        seen = [item for item in self.studio("clients")["clients"] if item["id"] == made["id"]]
        self.assertTrue(seen[0]["logo"].startswith("data:image/png;base64,"))
        self.assertIn("logo", self.refused("save_client", name="Bad", logo="data:,?")["message"])


class Terminal(_Projects):
    def do(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["do"] + list(words) + ["--projects", str(self.store.root)])
        return code, out.getvalue(), err.getvalue()

    def test_any_operation_with_typed_arguments(self):
        code, out, _ = self.do()
        self.assertEqual(code, 0)
        for name in OPERATIONS:
            self.assertIn(name, out)
        code, out, _ = self.do("save_client", "name=2026", "accent=null")
        self.assertEqual((code, json.loads(out)["client"]["name"]), (0, "2026"))
        text = self.write("note.txt", "Plus lent, déjà")
        code, out, _ = self.do("add_comment", "project=" + self.project.id, "text=@" + str(text))
        self.assertEqual(code, 0)
        self.assertIn("Plus lent, déjà", out)
        paths = self.write("a.md", "# Box\n")
        self.assertEqual(self.do("add_inputs", "project=" + self.project.id,
                                 "paths=" + str(paths))[0], 0)

    def test_mistakes_say_what_was_expected(self):
        for words, said in ((["nothing"], "no operation"), (["get_project", "x"], "NAME=VALUE"),
                            (["get_project"], "project")):
            code, _, err = self.do(*words)
            self.assertEqual(code, 1)
            self.assertIn(said, err)
        latin = Path(self.write("latin.txt", ""))
        latin.write_bytes("déjà".encode("latin-1"))
        for path in (latin, latin.with_name("missing.txt")):
            code, _, err = self.do("add_comment", "project=" + self.project.id,
                                   "text=@" + str(path))
            self.assertEqual(code, 1)
            self.assertIn("cannot be read", err)


if __name__ == "__main__":
    unittest.main()
