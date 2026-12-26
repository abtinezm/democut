"""Series, their numbers and their days, and the line of renders that survives a stop."""

from __future__ import annotations

import datetime
import json
import re
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from democut import episode, jobs, operations, platforms, post, render, renderqueue, series
from democut import motion, theme
from democut import platform_support as plat
from democut.plan import EditPlan, PlanError
from democut.project import ProjectError
from tests.helpers import TempDirCase
from tests.test_openings import a_plan


def waited(condition, seconds=10.0):
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            raise AssertionError("it never happened")
        time.sleep(0.02)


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

    def written(self, name="Box", **plan):
        project = self.do("create_project", name=name)["id"]
        self.do("set_plan", project=project, plan=a_plan(**plan))
        return project

    def compiled(self, name):
        project = self.app.store.open(name)
        return project.compile(project.plan())

    def three(self, **more):
        return self.do("create_series", name="Tools", language="en", episodes=[
            {"name": "One"}, {"name": "Two"}, {"name": "Three"}], **more)["series"]


class Numbers(unittest.TestCase):
    def test_every_mistake_is_told(self):
        for raw in ([], {"number": 0}, {"number": "2"}, {"number": 501}, {"number": True},
                    {"number": 1, "series": "x" * 41}):
            problems = []
            episode.parse(raw, problems)
            self.assertTrue(problems, raw)

    def test_the_mark_follows_the_language(self):
        plan = mock.Mock(episode={"series": "Outils", "number": 2}, language="fr")
        self.assertEqual(episode.mark(plan), "ÉP. 2")
        self.assertEqual(episode.line(plan), "Outils, épisode 2")
        plan.language = "en"
        self.assertEqual(episode.mark(plan, True), "EPISODE 2")
        self.assertEqual(episode.mark(mock.Mock(episode=None)), "")


class Dates(unittest.TestCase):
    def test_past_calendar_dates_remain_readable_in_both_studio_themes(self):
        studio = Path(series.__file__).parent / "studio"
        css = (studio / "studio.css").read_text(encoding="utf-8")
        tokens = (studio / "tokens.css").read_text(encoding="utf-8")
        found = re.search(r"\.days \.past\s*\{[^}]*opacity:\s*([.\d]+)", css)
        opacity = float(found.group(1)) if found else 1.0
        for block in re.findall(r":root(?:\[data-base=paper\])?\s*\{(.*?)\}", tokens, re.S):
            colours = dict(re.findall(r"--(bg|dim):\s*(#[A-Fa-f0-9]{6})", block))
            if not colours:
                continue
            bg, ink = colours["bg"], colours["dim"]
            visible = "#" + "".join("%02x" % round(
                int(ink[at:at + 2], 16) * opacity + int(bg[at:at + 2], 16) * (1 - opacity))
                                    for at in (1, 3, 5))
            self.assertGreaterEqual(theme.contrast(visible, bg), 4.5, bg)

    def test_they_fall_on_the_days_asked_and_never_twice(self):
        self.assertEqual(series.spread(["monday", "thursday"], "2026-05-12", 3, ["2026-05-18"]),
                         ["2026-05-14", "2026-05-21", "2026-05-25"])
        self.assertEqual(series.spread([], "2026-05-12", 2), ["2026-05-12", "2026-05-13"])
        tomorrow = datetime.date.today() + datetime.timedelta(days=1)
        self.assertEqual(series.spread([], None, 1), [tomorrow.isoformat()])

    def test_a_date_that_does_not_exist(self):
        for value in ("2026-02-30", "0002-05-12", "tomorrow"):
            with self.assertRaises(ProjectError):
                series.day(value)


class ASeries(_Store):
    def test_each_episode_has_its_number_its_look_and_its_day(self):
        made = self.three(days=["monday"], start="2026-05-11")
        self.assertEqual([one["number"] for one in made["episodes"]], [1, 2, 3])
        self.assertEqual([one["planned"] for one in made["episodes"]],
                         ["2026-05-11", "2026-05-18", "2026-05-25"])
        self.assertEqual(len({one["look"] for one in made["episodes"]}), 3)
        more = self.do("create_series", series=made["id"], episodes=[{"name": "Four"}],
                       days=["monday"], start="2026-05-11")["series"]
        self.assertEqual((more["episodes"][3]["number"], more["episodes"][3]["planned"]),
                         (4, "2026-06-01"))
        self.assertNotIn(more["episodes"][3]["look"], [one["look"] for one in made["episodes"]])

    def test_the_same_look_when_asked(self):
        model = self.written()
        self.do("set_style", project=model, style={"look": "manga"})
        made = self.three(like=model, looks="same")
        self.assertEqual({one["look"] for one in made["episodes"]}, {"manga"})

    def test_a_project_that_was_there_keeps_its_look(self):
        mine = self.written()
        self.do("set_style", project=mine, style={"look": "blueprint"})
        made = self.do("create_series", name="Tools", episodes=[{"name": "New"}, {"project": mine}])
        self.assertEqual(made["series"]["episodes"][1]["look"], "blueprint")
        self.assertIn("already in a series", self.refused(
            "create_series", name="Other", episodes=[{"project": mine}]))

    def test_a_mistake_makes_nothing(self):
        self.assertIn("name or project", self.refused(
            "create_series", name="Tools", episodes=[{"name": "One"}, {}]))
        self.assertIn("not a date", self.refused("create_series", name="Tools", start="2026-02-30",
                                                 episodes=[{"name": "One"}]))
        self.assertEqual((self.app.store.list(), series.Series(self.app.store.root).names()),
                         ([], []))
        self.three()
        self.assertIn("already a series", self.refused("create_series", name="Tools",
                                                       episodes=[{"name": "One"}]))
        self.assertIn("give name", self.refused("create_series", episodes=[{"name": "One"}]))

    def test_the_voice_of_a_model_speaks_in_each_unless_the_plan_names_one(self):
        model = self.written(voice={"engine": "pocket", "name": "alba"})
        made = self.three(like=model)
        first, second = [one["project"] for one in made["episodes"][:2]]
        silent = a_plan()
        del silent["voice"]
        self.do("set_plan", project=first, plan=silent)
        self.do("set_plan", project=second, plan=a_plan())
        voices = [self.compiled(name)["voice"].get("name") for name in (first, second)]
        self.assertEqual(voices[0], "alba")
        self.assertNotEqual(voices[1], "alba")

    def test_the_number_is_the_projects_and_not_the_plans(self):
        made = self.three()
        first = made["episodes"][0]["project"]
        self.do("set_plan", project=first, plan=a_plan(episode={"series": "Mine", "number": 9}))
        plan = self.compiled(first)
        self.assertEqual(plan["episode"], {"series": "Tools", "number": 1})
        self.assertIn("already episode 2", self.refused("update_project", project=first, episode=2))
        self.assertEqual(self.do("update_project", project=first, episode=7)["episode"]["number"], 7)
        self.assertIsNone(self.do("update_project", project=first, episode=None)["episode"])
        self.assertNotIn("episode", self.compiled(first))

    def test_a_day_is_planned_and_taken_back(self):
        project = self.written()
        self.assertEqual(self.do("update_project", project=project, planned="2026-05-12")["planned"],
                         "2026-05-12")
        self.assertIn("not a date", self.refused("update_project", project=project,
                                                 planned="2026-13-12"))
        self.assertIsNone(self.do("update_project", project=project, planned=None)["planned"])


class OnThePicture(TempDirCase):
    def plan(self, **more):
        return EditPlan(a_plan(episode={"series": "Tools", "number": 2}, **more),
                        base_dir=self.path(""))

    def test_motion_says_it_on_every_scene_and_on_the_cover(self):
        motion.write_props(self.plan(), Path(self.path("")))
        props = json.loads((Path(self.path("")) / "props.json").read_text(encoding="utf-8"))
        self.assertEqual(props["hud"]["episode"], "EP. 2")
        self.assertEqual(props["cover"]["episode"]["text"], "TOOLS · EPISODE 2")
        title, chip = props["cover"]["title"]["rect"], props["cover"]["episode"]["rect"]
        self.assertLessEqual(chip["y"] + chip["h"], title["y"])

    def test_a_long_name_leaves_the_number_on_the_cover(self):
        plan = EditPlan(a_plan(episode={"series": "W" * 40, "number": 2}), base_dir=self.path(""))
        motion.write_props(plan, Path(self.path("")))
        props = json.loads((Path(self.path("")) / "props.json").read_text(encoding="utf-8"))
        self.assertEqual(props["cover"]["episode"]["text"], "EPISODE 2")

    def test_the_texts_name_the_series(self):
        plan = self.plan()
        made = platforms.texts(plan, post.draft(plan), [], None)
        self.assertIn("Tools, episode 2", made["tiktok"]["text"])
        self.assertIn("Ep. 2", made["shorts"]["title"])

    def test_a_plan_with_a_wrong_number_is_refused(self):
        with self.assertRaises(PlanError):
            EditPlan(a_plan(episode={"number": 0}), base_dir=self.path(""))


class TheLine(_Store):
    """The queue, with renders that only leave the files a render leaves."""

    def setUp(self):
        super().setUp()
        self.made, self.going = [], threading.Event()
        self.going.set()

        def rendered(project_folder, plan, folder, record, voice_engine, wants_qa):
            from democut import activity
            while not self.going.is_set():
                activity.current().check()
                time.sleep(0.01)
            plat.write_text(folder / "edit-plan.json", json.dumps(plan.to_dict()))
            (folder / "final.mp4").write_bytes(b"film")
            self.made.append(record["project"])

        patcher = mock.patch.object(jobs, "_render", rendered)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.going.set)

    def states(self):
        return [entry["state"] for entry in self.app.queue.view()]

    def again(self):
        """The program ends, and another one starts on the same folder."""
        self.app.close()
        self.app = operations.App(self.path("store"))

    def test_they_are_rendered_in_order(self):
        names = [self.written(name) for name in ("c", "a", "b")]
        done = self.do("render_queue", projects=names, wait=True)
        self.assertEqual([entry["state"] for entry in done["queue"]], ["done"] * 3)
        self.assertEqual(self.made, names)

    def test_a_series_leaves_out_what_is_made_or_posted_or_not_written(self):
        episodes = [one["project"] for one in self.three()["episodes"]]
        self.assertIn("no plan", self.refused("render_queue", series="tools"))
        for name in episodes[:2]:
            self.do("set_plan", project=name, plan=a_plan())
        self.do("render_queue", series="tools", wait=True)
        self.assertEqual(self.made, episodes[:2])
        self.do("set_plan", project=episodes[2], plan=a_plan())
        done = self.do("render_queue", series="tools", wait=True)
        self.assertEqual(self.made, episodes)
        self.assertEqual(len(done["notes"]), 2)
        # Another number is another video.
        self.do("update_project", project=episodes[0], episode=9)
        self.do("render_queue", series="tools", wait=True)
        self.assertEqual(self.made, episodes + episodes[:1])

    def test_what_was_cut_short_starts_again_with_another_program(self):
        names = [self.written(name) for name in ("a", "b", "c")]
        self.going.clear()
        self.do("render_queue", projects=names)
        waited(lambda: self.states()[0] == "running")
        self.again()
        self.assertEqual(self.states(), ["interrupted"] * 3)
        self.going.set()
        done = self.do("render_queue", wait=True)
        self.assertEqual(len(done["notes"]), 3)
        self.assertEqual((self.states(), self.made), (["done"] * 3, names))
        self.assertEqual(self.do("render_queue")["notes"], [])

    def test_a_server_takes_it_up_by_itself_but_not_for_ever(self):
        self.going.clear()
        name = self.written()
        self.do("render_queue", projects=[name])
        for _ in range(renderqueue.TRIES - 1):
            self.again()
            self.assertEqual(self.app.queue.go_on(asked=False), [name])
        self.again()
        self.assertEqual(self.app.queue.go_on(asked=False), [])
        self.assertEqual(self.do("render_queue")["notes"], [name + " was cut short: started again"])

    def test_a_job_that_only_seems_dead_is_looked_at_twice(self):
        self.going.clear()
        self.do("render_queue", projects=[self.written()])
        entry = self.app.queue._read()[0]
        asleep = dict(self.app.jobs.status(entry["job"]), state="interrupted", finished=None)
        with mock.patch.object(self.app.queue.jobs, "status", return_value=asleep):
            self.assertFalse(self.app.queue._due(entry, False))
            self.assertTrue(self.app.queue._due(entry, False))

    def test_stop_and_cancel_are_final(self):
        names = [self.written(name) for name in ("a", "b", "c")]
        self.going.clear()
        first = self.do("render_queue", projects=names)["queue"][0]["job"]["job"]
        waited(lambda: self.states()[0] == "running")
        self.do("cancel_job", job=first)
        waited(lambda: self.states()[1] == "running")
        self.assertEqual(self.states()[0], "cancelled")
        self.do("render_queue", stop=True)
        waited(lambda: set(self.states()) == {"cancelled"})
        self.again()
        self.assertEqual(self.app.queue.go_on(asked=False), [])
        self.assertEqual(self.made, [])

    def test_the_same_one_is_not_doubled(self):
        self.going.clear()
        first, second = self.written("a"), self.written("b")
        self.do("render_queue", projects=[first, second])
        waited(lambda: self.states()[0] == "running")
        self.do("render_queue", projects=[second])
        self.assertEqual(len(self.states()), 2)

    def test_the_ones_that_wait_give_signs_of_life(self):
        self.going.clear()
        self.do("render_queue", projects=[self.written("a"), self.written("b")])
        waited(lambda: self.states()[0] == "running")
        waiting = self.app.jobs._line[-1]
        with mock.patch.object(waiting, "beat") as beat:
            self.app.jobs._beat()
        self.assertTrue(beat.called)

    def test_the_studio_shows_the_line_and_the_days(self):
        from democut import studio_api
        made = self.three(days=["monday"], start="2026-05-11")
        first = made["episodes"][0]["project"]
        self.do("set_plan", project=first, plan=a_plan())
        self.do("render_queue", series="tools", wait=True)
        seen = studio_api.run(self.app, "programme", {})
        self.assertEqual([(film["ready"], film["checked"]) for film in seen["films"]
                          if film["id"] == first], [(True, False)])
        self.assertEqual(len(seen["films"]), 3)
        self.assertEqual((seen["series"][0]["name"], len(seen["queue"])), ("Tools", 1))

    def test_a_render_that_was_never_checked_is_ready_and_not_checked(self):
        from democut import renderqueue, studio_api
        first = self.three()["episodes"][0]["project"]
        with mock.patch.object(renderqueue, "finished", return_value={"state": "done"}):
            seen = studio_api.run(self.app, "programme", {})
        self.assertEqual([(film["ready"], film["checked"]) for film in seen["films"]
                          if film["id"] == first], [(True, False)])


class TheCache(TempDirCase):
    def test_ffmpeg_does_not_reuse_a_scene_of_another_episode(self):
        keys = set()
        for number in (1, 2):
            plan = EditPlan(a_plan(episode={"number": number}),
                            base_dir=self.path(""))
            ctx = render.Context(plan, Path(self.path("")), render.presets.load(plan.preset))
            keys.add(render._segment_cache_key(ctx, plan.scenes[0]))
        self.assertEqual(len(keys), 2)


if __name__ == "__main__":
    unittest.main()
