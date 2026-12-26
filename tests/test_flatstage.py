"""The looks of the FFmpeg engine: printed grounds, type, stickers, captions."""

from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path

from democut import clearance, ffmpeg, flatart, looks, overlays, qa, render, sheet
from democut.plan import EditPlan
from tests.helpers import TempDirCase, make_clip, minimal_plan, requires_ffmpeg

REPO = Path(__file__).resolve().parent.parent
TEN = [slug for slug in looks.available() if slug != "salle-de-montage"]


class LaidOutCase(TempDirCase):
    def lay_out(self, raw, slug, base):
        plan = EditPlan(dict(raw, style={"look": slug}), base_dir=str(base))
        work = Path(self.path(slug))
        shutil.rmtree(str(work), ignore_errors=True)
        work.mkdir(parents=True)
        preset, _ = render.preset_for(plan)
        ctx = render.Context(plan, work, preset)
        for scene in plan.scenes:
            render._SCENE_RENDERERS[scene.type](ctx, scene)
        return ctx

    def example(self, slug, name="cli"):
        folder = REPO / "examples" / name
        raw = json.loads((folder / "edit-plan.json").read_text(encoding="utf-8"))
        return self.lay_out(raw, slug, folder)


class LayoutTests(LaidOutCase):
    def test_type_cards_and_stickers_keep_their_distance_in_every_look(self):
        for slug in TEN:
            with self.subTest(look=slug):
                printer = self.example(slug).printer
                self.assertEqual(clearance.crowded(printer.layout()), [])
                self.assertEqual(printer.warnings, [])
                words = [choice["item"].text() for scene in printer.plan.scenes
                         for choice in printer.stuck.get(scene.id, [])]
                self.assertIn("TOUT VERT", words)
                self.assertGreaterEqual(len(words), 2)

    def test_no_sticker_covers_a_line_that_is_on_screen(self):
        for slug in TEN:
            printer = self.example(slug).printer
            for scene in printer.plan.scenes:
                rows = [shape for shape in printer.shapes[scene.id] if shape["what"] == "row"]
                for choice in printer.stuck.get(scene.id, []):
                    box = clearance.bounds(choice["corners"])
                    for row in rows:
                        if row["from"] / 30.0 < choice["end"]:
                            self.assertEqual(
                                overlays.overlap(box, clearance.bounds(row["corners"])), 0,
                                (slug, scene.id, row["text"]))

    def test_the_marked_word_is_marked_in_capitals_too(self):
        for slug in TEN:
            printer = self.example(slug).printer
            scene = next(item for item in printer.plan.scenes if item.type == "title")
            title = printer._poster(scene, None)[0]
            self.assertEqual([word.lower() for line in title.lines for word, role in line
                              if role == "accent"], ["mort"], slug)

    def test_a_drawing_leaves_its_place_to_words(self):
        page = flatart.Page("end", "#000000", 1, 1, "x")
        box = {"x": 500, "y": 500, "w": 100, "h": 100}
        self.assertTrue(page.clear(box))
        self.assertEqual(page.drawn, [box])         # and a sticker goes around it
        page.words = [{"x": 100, "y": 450, "w": 420, "h": 80}]
        self.assertFalse(page.clear(box))
        self.assertTrue(page.clear(dict(box, x=530)))

    def test_an_italic_is_asked_for(self):
        self.assertIn("\\i1", sheet._libass("bodoni-italic")[2])
        self.assertNotIn("\\i1", sheet._libass("bodoni")[2])

    def test_what_this_engine_still_cannot_draw_is_said(self):
        folder = REPO / "examples/cli"
        raw = json.loads((folder / "edit-plan.json").read_text(encoding="utf-8"))
        # The last one names no look: a plan from before the looks wears the house one.
        for extra, stickers in (({"style": {"look": "riso-zine"}}, False),
                                ({"style": {"look": "salle-de-montage"}}, True),
                                ({"style": {}, "preset": "terminal"}, True)):
            plan = EditPlan(dict(raw, **extra), base_dir=str(folder))
            worn = render.preset_for(plan)[0].get("look")
            told = " ".join(render.unsupported_features(plan, worn))
            self.assertIn("emoji", told)
            self.assertEqual("stickers" in told, stickers)
            self.assertEqual("accent words" in told, stickers)


class MaskTests(LaidOutCase):
    @requires_ffmpeg
    def test_a_sticker_stays_off_a_mask(self):
        make_clip(self.path("rush.mp4"))
        raw = minimal_plan("rush.mp4")
        scene = next(item for item in raw["scenes"] if item["type"] == "capture")
        scene["masks"] = [{"x": 0, "y": 0, "w": 160, "h": 90, "reason": "private"}]
        scene["sticker"] = {"text": "NEUF", "shape": "stamp"}
        for slug in ("riso-zine", "manga"):
            printer = self.lay_out(raw, slug, self.tmp).printer
            self.assertEqual(len(printer.stuck[scene["id"]]), 1, printer.warnings)
            self.assertEqual(clearance.crowded(printer.layout()), [])


@requires_ffmpeg
class PrintTests(LaidOutCase):
    def test_every_look_prints_its_art(self):
        """The ground is no plain colour, and two looks never share one."""
        seen = set()
        for slug in TEN:
            ctx = self.example(slug)
            scene = ctx.plan.scenes[2]
            ctx.printer.print_ground(scene.id, ctx.fonts_dir)
            pixels, width, height = ffmpeg.read_rgb_frame(
                ctx.work / ("ground-%s.png" % scene.id), 0)
            self.assertEqual((width, height), (1080, 1920))
            self.assertGreater(len({pixels[at:at + 3] for at in range(0, len(pixels), 3 * 997)}),
                               2, slug)
            seen.add(hash(pixels))
        self.assertEqual(len(seen), len(TEN))

    def test_a_whole_video_reports_its_layout(self):
        make_clip(self.path("rush.mp4"))
        plan = EditPlan(dict(minimal_plan("rush.mp4"), style={"look": "scrapbook"}),
                        base_dir=self.tmp)
        result = render.render(plan, Path(self.path("out")), voice_engine="none")
        report = qa.Report("final.mp4")
        qa._check_layout(report, result.report)
        self.assertEqual(report.checks[0].status, qa.PASS)
        self.assertEqual(len(result.report["layout"]["scenes"]), len(plan.scenes))


if __name__ == "__main__":
    unittest.main()
