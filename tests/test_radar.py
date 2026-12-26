"""What to show next: two public services, one list a day, and the user's own choices."""

import datetime
import json
import os
import shutil
import time
import unittest
from unittest import mock

from democut import cli, operations, radar, web_assets
from democut.project import ProjectError
from tests.test_studio import _Studio
from tests.test_cli import run_cli


def day(back):
    return (datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(days=back)).strftime("%Y-%m-%dT%H:%M:%SZ")


def item(name, stars=1000, about="A terminal tool", **more):
    return dict({"full_name": name, "description": about, "stargazers_count": stars,
                 "forks_count": stars // 10, "open_issues_count": 12, "language": "Rust",
                 "license": {"spdx_id": "MIT"}, "topics": [], "homepage": "",
                 "created_at": day(5)}, **more)


class Web(object):
    """GitHub and Hacker News, as they answer."""

    def __init__(self, items, hits=(), repos=()):
        self.items, self.hits = list(items), list(hits)
        self.repos = {one["full_name"]: one for one in repos}
        self.asked, self.broken = [], None

    def __call__(self, url, headers=None, limit=None):
        self.asked.append(url)
        if self.broken and self.broken[0] in url:
            raise web_assets.AssetError(self.broken[1])
        if "/search/repositories" in url:
            return {"items": self.items}
        if url.startswith(radar.HN):
            return {"hits": self.hits if "show_hn" in url else []}
        if url.endswith("/stargazers/history"):
            today = datetime.datetime.now(datetime.timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0)
            sunday = today - datetime.timedelta(days=(today.weekday() + 1) % 7)
            return [{"week": int((sunday - datetime.timedelta(days=7 * back)).timestamp()),
                     "total": 70, "days": [10] * 7} for back in range(3)]
        if "/contributors" in url:
            return [{}] * 4
        return self.repos[url.split("/repos/")[1]]


def show(name, points=120):
    return {"url": "https://github.com/%s" % name, "points": points, "num_comments": 7,
            "objectID": "42"}


class TheRadar(_Studio):
    def setUp(self):
        super(TheRadar, self).setUp()
        shutil.rmtree(str(self.app.store.root / radar.FOLDER), ignore_errors=True)
        self.web = Web([item("a/one"), item("b/two", 5000, "An awesome list of prompts"),
                        item("c/three", 900, "A web app to draw", language="TypeScript",
                             homepage="https://three.example")])
        for patch in (mock.patch.object(web_assets, "_get_json", self.web),
                      mock.patch.dict(os.environ, {"DEMOCUT_OFFLINE": ""})):
            patch.start()
            self.addCleanup(patch.stop)

    def names(self, **given):
        return [one["name"] for one in self.do("find_subjects", **given)["subjects"]]

    def refusal(self, name, **given):
        with self.assertRaises(ProjectError) as caught:
            operations.run(self.app, name, given)
        return str(caught.exception)

    def test_the_best_subject_is_one_that_can_be_filmed(self):
        found = self.do("find_subjects")
        self.assertEqual([one["name"] for one in found["subjects"]][-1], "b/two")
        first = next(one for one in found["subjects"] if one["name"] == "a/one")
        self.assertEqual((first["week"], first["contributors"], first["licence"]), (70, 4, "MIT"))
        self.assertEqual(first["film"], {"place": "terminal", "ease": "easy"})
        self.assertEqual(found["notes"], [])

    def test_a_list_is_kept_for_the_day(self):
        self.names()
        asked = len(self.web.asked)
        self.names()
        self.assertEqual(len(self.web.asked), asked)
        self.names(again=True)
        self.assertEqual(len(self.web.asked), 2 * asked)

    def test_people_who_presented_theirs_are_found_too(self):
        self.web.hits = [show("d/four"), {"url": "https://example.org/x", "points": 900}]
        self.web.repos = {"d/four": item("d/four", 40)}
        four = next(one for one in self.do("find_subjects")["subjects"]
                    if one["name"] == "d/four")
        self.assertEqual(four["hn"], {"points": 120, "comments": 7,
                                      "url": "https://news.ycombinator.com/item?id=42"})

    def test_what_should_not_be_shown_is_left_out_and_counted(self):
        self.web.items += [item("e/x", about="Uncensored AI girl generator"),
                           item("f/y", about="An editor", topics=["jailbreak"]),
                           item("g/z", about="Cracked Photoshop keygen")]
        found = self.do("find_subjects")
        self.assertEqual((len(found["subjects"]), found["left_out"]), (3, 3))

    def test_ordinary_words_are_not_mistaken(self):
        for words in ("Unit tests for adults and children", "A pirouette", "Terminal chess",
                      "Crackle, a sound library", "A cheatsheet for git"):
            repo = radar._repo(item("a/b", about=words))
            self.assertTrue(radar.proper(repo), words)

    def test_keep_refuse_and_forget(self):
        self.names()
        kept = self.do("judge_subject", repo="a/one", decision="keep")["kept"]
        self.assertEqual([(one["name"], one["project"]) for one in kept], [("a/one", None)])
        self.do("judge_subject", repo="C/Three", decision="refuse")
        self.assertEqual(self.names(), ["b/two"])
        self.assertEqual(self.do("judge_subject", repo="a/one", decision="forget")["kept"], [])
        self.assertIn("a/one", self.names())
        self.refusal("judge_subject", repo="no/body", decision="keep")
        self.refusal("judge_subject", repo="../../etc", decision="keep")

    def test_a_repository_already_made_is_not_proposed(self):
        made = self.do("create_project", name="One")["id"]
        self.app.store.open(made).add_text(
            "README", "# One\n\nA tool.", url="https://github.com/h/Made#readme")
        self.web.items.append(item("h/made"))
        self.assertNotIn("h/made", self.names())
        self.assertIn("a/one", self.names())

    def test_a_service_that_fails(self):
        self.web.broken = ("/search/repositories", "%s: HTTP 403" % radar.GITHUB)
        self.assertIn("hourly limit", self.refusal("find_subjects"))
        self.web.broken = None
        self.names()
        self.web.broken = ("/search/repositories", "%s: HTTP 502" % radar.GITHUB)
        found = self.do("find_subjects", again=True)
        self.assertEqual(len(found["subjects"]), 3)
        self.assertIn("This is the list of", found["notes"][0])

    def test_missing_numbers_are_unknown_not_zero(self):
        self.web.broken = ("/stargazers/", "%s: HTTP 500" % radar.GITHUB)
        found = self.do("find_subjects")
        self.assertIsNone(found["subjects"][0]["week"])
        self.assertIn("some numbers are missing", found["notes"][0])
        asked = len(self.web.asked)
        cached = self.do("find_subjects")
        self.assertEqual(len(self.web.asked), asked)
        self.assertIn("some numbers are missing", cached["notes"][0])
        self.web.broken = None
        self.assertEqual(self.do("find_subjects", again=True)["subjects"][0]["week"], 70)

    def test_offline_asks_nothing(self):
        with mock.patch.dict(os.environ, {"DEMOCUT_OFFLINE": "1"}):
            self.refusal("find_subjects")
        self.assertEqual(self.web.asked, [])

    def test_opening_the_studio_asks_nothing(self):
        self.assertEqual(self.studio("radar"), {
            "at": None, "subjects": [], "left_out": 0, "notes": [], "kept": []})
        self.names()
        asked = len(self.web.asked)
        self.assertEqual(len(self.studio("radar")["subjects"]), 3)
        self.assertEqual(len(self.web.asked), asked)

    def test_a_topic_is_only_words(self):
        self.names(topic='cli" user:x&sort=forks')
        self.assertIn("q=cli+user+x+sort+forks+created", self.web.asked[0])

    def test_the_folder_is_not_a_project(self):
        self.names()
        self.assertNotIn(radar.FOLDER, [project.id for project in self.app.store.list()])

    def test_the_command(self):
        root = str(self.app.store.root)
        code, out, _ = run_cli(["radar", "--projects", root])
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("https://github.com/a/one", out)
        code, _, _ = run_cli(["radar", "--projects", root, "--keep", "a/one"])
        self.assertEqual(code, cli.EXIT_OK)
        code, out, _ = run_cli(["radar", "--projects", root, "--json"])
        self.assertEqual(json.loads(out)["kept"][0]["name"], "a/one")


class Judging(unittest.TestCase):
    def test_warnings(self):
        repo = radar._repo(item("a/b", 5000, forks_count=5, license=None))
        self.assertEqual(radar.warnings(dict(repo, contributors=1)),
                         [radar.NO_LICENCE, radar.ALONE, radar.QUIET])
        repo = radar._repo(item("a/b", license={"spdx_id": "NOASSERTION"}))
        self.assertEqual(radar.warnings(dict(repo, contributors=3)), [radar.UNCLEAR_LICENCE])

    def test_where_it_is_filmed(self):
        for about, ease in (("A PostgreSQL client for the terminal", "easy"),
                            ("An iOS app to scan receipts", "medium"),
                            ("Foundation model for robots", "hard"),
                            ("A Rust library for dates", "hard"), ("", "medium")):
            self.assertEqual(radar.filming(radar._repo(item("a/b", about=about)))["ease"],
                             ease, about)

    def test_the_repository_of_an_address(self):
        self.assertEqual(radar._of_github("https://github.com/a/b.git"), "a/b")
        self.assertEqual(radar._of_github("https://github.com/a/b/tree/main"), "a/b")
        self.assertEqual(radar._of_github("https://evil.example/github.com/a/b"), "")
        self.assertEqual(radar._of_github("https://github.com/a"), "")

    def test_old_details_go_away(self):
        kept = {"details": {"a/b": {"at": "2020-01-01T00:00:00Z"}}}
        radar._details(kept, {"c/d": {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}})
        self.assertEqual(list(kept["details"]), ["c/d"])

    def test_a_name_is_checked(self):
        with self.assertRaises(ProjectError):
            radar.Radar(mock.Mock(root="/nowhere")).judge("a", radar.KEEP)


if __name__ == "__main__":
    unittest.main()
