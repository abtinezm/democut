"""Rendering: geometry arithmetic, and one real end-to-end export."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.helpers import (
    TempDirCase,
    make_clip,
    make_image,
    make_voice_file,
    minimal_plan,
    requires_ffmpeg,
)

from democut import EXPORT, assets, ffmpeg, render as render_module
from democut.plan import EditPlan


class HexTests(unittest.TestCase):
    def test_hex_to_ffmpeg(self):
        self.assertEqual(render_module.hex_to_ffmpeg("#0E1116"), "0x0E1116")
        self.assertEqual(render_module.hex_to_ffmpeg("4C9AFF"), "0x4C9AFF")

    def test_alpha_is_appended(self):
        self.assertEqual(render_module.hex_to_ffmpeg("#000000", 0.5), "0x000000@0.500")


class FillRegionTests(unittest.TestCase):
    REGION = {"x": 40, "y": 350, "w": 1000, "h": 1070}
    PADDING = 14

    def fill(self, source_w, source_h, focus=None, fit="fill"):
        return render_module.fill_region(self.REGION, source_w, source_h, focus,
                                         self.PADDING, fit)

    def test_no_focus_is_the_old_contain_behaviour(self):
        # The safe default: nothing is cropped away when no focus is given.
        fitted = self.fill(1600, 900, None)
        clip = fitted["clip"]
        self.assertEqual(fitted["crop"], {"x": 0, "y": 0, "w": 1600, "h": 900})
        self.assertAlmostEqual(clip["w"] / float(clip["h"]), 1600 / 900.0, places=2)

    def test_never_exceeds_the_region(self):
        for source in ((1600, 900), (900, 1600), (4000, 100), (100, 4000)):
            fitted = self.fill(source[0], source[1])
            self.assertLessEqual(fitted["clip"]["w"], self.REGION["w"])
            self.assertLessEqual(fitted["clip"]["h"], self.REGION["h"])

    def test_a_focus_area_is_blown_up_to_fill_the_region(self):
        # The defect this exists to fix: a small region of a wide capture used
        # to be letterboxed into a strip. It must now fill the stage.
        narrow = self.fill(1280, 800, None)
        focused = self.fill(1280, 800, {"x": 250, "y": 225, "w": 640, "h": 190})
        self.assertGreater(focused["scale"], narrow["scale"] * 1.5)
        area = focused["clip"]["w"] * focused["clip"]["h"]
        self.assertGreater(area / float(1080 * 1920), 0.40)

    def test_the_focus_area_is_never_cropped_into(self):
        focus = {"x": 250, "y": 225, "w": 640, "h": 190}
        fitted = self.fill(1280, 800, focus)
        crop = fitted["crop"]
        self.assertLessEqual(crop["x"], focus["x"])
        self.assertLessEqual(crop["y"], focus["y"])
        self.assertGreaterEqual(crop["x"] + crop["w"], focus["x"] + focus["w"])
        self.assertGreaterEqual(crop["y"] + crop["h"], focus["y"] + focus["h"])

    def test_the_crop_window_stays_inside_the_source(self):
        # A focus hard against an edge must not pull the window out of bounds.
        fitted = self.fill(1280, 800, {"x": 0, "y": 740, "w": 200, "h": 60})
        crop = fitted["crop"]
        self.assertGreaterEqual(crop["x"], 0)
        self.assertGreaterEqual(crop["y"], 0)
        self.assertLessEqual(crop["x"] + crop["w"], 1280)
        self.assertLessEqual(crop["y"] + crop["h"], 800)

    def test_contain_ignores_the_focus_and_shows_the_whole_frame(self):
        fitted = self.fill(1280, 800, {"x": 250, "y": 225, "w": 640, "h": 190},
                           fit="contain")
        self.assertEqual(fitted["crop"], {"x": 0, "y": 0, "w": 1280, "h": 800})

    def test_the_card_hugs_the_clip(self):
        fitted = self.fill(4000, 400, None)
        self.assertLess(fitted["card"]["h"], self.REGION["h"])
        self.assertEqual(fitted["card"]["h"],
                         fitted["clip"]["h"] + 2 * self.PADDING)

    def test_the_card_is_centred_in_the_region(self):
        fitted = self.fill(4000, 400, None)
        card = fitted["card"]
        region_centre = self.REGION["y"] + self.REGION["h"] / 2.0
        card_centre = card["y"] + card["h"] / 2.0
        self.assertAlmostEqual(region_centre, card_centre, delta=2)

    def test_dimensions_are_even_for_yuv420p(self):
        fitted = self.fill(1601, 901, None)
        for value in (fitted["clip"]["w"], fitted["clip"]["h"],
                      fitted["card"]["x"], fitted["card"]["y"]):
            self.assertEqual(value % 2, 0, "%d is odd" % value)

    def test_a_degenerate_source_does_not_divide_by_zero(self):
        fitted = self.fill(0, 0, None)
        self.assertGreater(fitted["clip"]["w"], 0)


class TextPoolTests(TempDirCase):
    def test_text_goes_to_a_utf8_file_not_the_filter_string(self):
        pool = render_module.TextPool(Path(self.tmp))
        relative = pool.add("à l'écran : 100 % — ça marche")
        self.assertTrue(relative.startswith("text/"))
        written = (Path(self.tmp) / relative).read_bytes().decode("utf-8")
        self.assertEqual(written, "à l'écran : 100 % — ça marche")

    def test_each_call_gets_its_own_file(self):
        pool = render_module.TextPool(Path(self.tmp))
        self.assertNotEqual(pool.add("a"), pool.add("b"))

    def test_drawtext_never_contains_the_text(self):
        pool = render_module.TextPool(Path(self.tmp))
        secret = "ne doit pas apparaître:dans:le:filtre"
        filter_string = render_module.drawtext(
            pool, secret, "fonts/x.ttf", 40, "0xFFFFFF", "0", "0"
        )
        self.assertNotIn("apparaître", filter_string)
        self.assertIn("expansion=none", filter_string)
        self.assertIn("textfile=", filter_string)


class EstimateCharsTests(unittest.TestCase):
    def test_bigger_font_fits_fewer_characters(self):
        self.assertGreater(
            render_module.estimate_max_chars(936, 44),
            render_module.estimate_max_chars(936, 86),
        )

    def test_never_returns_a_useless_width(self):
        self.assertGreaterEqual(render_module.estimate_max_chars(100, 400), 8)


@requires_ffmpeg
class AssetTests(TempDirCase):
    def test_fonts_are_bundled(self):
        self.assertEqual(assets.missing_fonts(), [])

    def test_licences_ship_outside_the_fonts_directory(self):
        # libass scans fontsdir and fails on anything that is not a font.
        described = assets.describe()
        self.assertTrue(described["licenses"])
        for path in Path(assets.FONTS_DIR).iterdir():
            self.assertIn(path.suffix.lower(), (".ttf", ".otf"))

    def test_staging_copies_them_under_a_relative_name(self):
        relative = assets.stage_fonts(Path(self.tmp))
        self.assertEqual(relative, "fonts")
        for name in assets.FONT_ROLES.values():
            self.assertTrue((Path(self.tmp) / "fonts" / name).is_file())


@requires_ffmpeg
class EndToEndRenderTests(TempDirCase):
    """One real render, checked as a file rather than as a promise."""

    @classmethod
    def setUpClass(cls):
        cls._shared = None

    def _render_short(self):
        clip = make_clip(self.path("rush d’Élodie.mp4"), width=1280, height=720, duration=6.0,
                         audio=False, rotation=90)
        image = make_image(self.path("artifact.png"), 800, 600)
        voices = Path(self.tmp) / "voices"
        voices.mkdir()
        for scene_id, length in (("hook", 1.2), ("capture", 2.0), ("term", 1.6),
                                 ("art", 1.4), ("cta", 1.2)):
            make_voice_file(voices / ("%s.wav" % scene_id), length)

        raw = {
            "version": 1,
            "project": "e2e",
            "language": "fr",
            "preset": "studio",
            "source_label": "DEMO SYNTHETIQUE",
            "voice": {"name": "Jacques", "rate": 180, "engine": "files"},
            "scenes": [
                {"id": "hook", "type": "title", "title": "Une promesse tenue",
                 "voice": "La promesse.", "tail": 0.12,
                 "evidence": "framing, no factual claim"},
                {"id": "capture", "type": "capture", "source": clip,
                 "label": "la preuve", "in": "00:00:00.500", "out": "00:00:02.500",
                 "zoom": {"x": 100, "y": 80, "w": 600, "h": 360},
                 "masks": [{"x": 150, "y": 120, "w": 200, "h": 60}],
                 "voice": "La preuve à l'écran.",
                 "evidence": "capture 00:00:00.5-00:00:02.5"},
                {"id": "term", "type": "terminal",
                 "lines": [{"text": "python -m democut qa out/final.mp4",
                            "kind": "command", "at": 0.0},
                           {"text": "QA PASS", "kind": "result", "at": 0.6}],
                 "voice": "La QA tranche.", "evidence": "real qa output"},
                {"id": "art", "type": "artifact", "source": image,
                 "caption": "artefact produit", "voice": "Un artefact.",
                 "evidence": "tests/helpers.py make_image"},
                {"id": "cta", "type": "cta", "title": "À toi de jouer",
                 "subtitle": "python -m democut render edit-plan.json",
                 "voice": "Une commande, et la vidéo sort prête à poster.",
                 "evidence": "framing, no factual claim"},
            ],
        }
        plan = EditPlan(raw, base_dir=self.tmp)
        out = Path(self.tmp) / "out"
        result = render_module.render(plan, out, voice_engine="files",
                                      voice_dir=voices, crf=28)
        return plan, result, out

    def test_render_produces_every_deliverable_and_a_real_mp4(self):
        plan, result, out = self._render_short()

        for name in render_module.DELIVERABLES:
            if name == "qa.json":
                continue
            self.assertTrue((out / name).is_file(), "%s is missing" % name)

        info = ffmpeg.probe(result.final, exact_duration=True)
        self.assertEqual(info.display_size(), (EXPORT["width"], EXPORT["height"]))
        self.assertEqual(info.video.codec, EXPORT["video_codec"])
        self.assertEqual(info.video.pix_fmt, EXPORT["pix_fmt"])
        self.assertAlmostEqual(info.video.fps, EXPORT["fps"], delta=0.05)
        self.assertEqual(info.audio.codec, EXPORT["audio_codec"])
        self.assertEqual(info.audio.sample_rate, EXPORT["audio_rate"])
        self.assertIs(ffmpeg.has_faststart(result.final), True)

        decoded = ffmpeg.decode_fully(result.final)
        self.assertEqual(decoded["errors"], [])
        self.assertAlmostEqual(info.duration, plan.total_duration, delta=0.25)

        # The work directory is cleaned up unless asked for.
        self.assertFalse((out / ".work").exists())

    def test_every_scene_renders_something_visible(self):
        plan, result, out = self._render_short()
        for scene in plan.scenes:
            moment = scene.start_time + scene.duration / 2
            data, _, _ = ffmpeg.read_gray_frame(result.final, moment)
            stats = ffmpeg.gray_stats(data)
            self.assertGreater(stats["stddev"], 5.0,
                               "scene %s looks blank" % scene.id)

    def test_the_mask_is_opaque_in_the_rendered_pixels(self):
        plan, result, out = self._render_short()
        report = json.loads((out / "render-report.json").read_text(encoding="utf-8"))
        entry = next(item for item in report["geometry"] if item["masks"])
        projection = entry["projection"]
        mask = entry["masks"][0]
        factor = projection["scale"]
        x = projection["offset"][0] + (mask["x"] - projection["zoom_origin"][0]) * factor
        y = projection["offset"][1] + (mask["y"] - projection["zoom_origin"][1]) * factor
        crop = (int(x) + 4, int(y) + 4,
                max(2, int(mask["w"] * factor) - 8), max(2, int(mask["h"] * factor) - 8))
        pixels, _, _ = ffmpeg.read_gray_frame(
            result.final, entry["start_time"] + 0.4, crop=crop
        )
        self.assertLess(ffmpeg.gray_stats(pixels)["stddev"], 3.0,
                        "the masked area still shows detail")

    def test_edit_plan_is_written_back_with_measured_timings(self):
        plan, result, out = self._render_short()
        written = json.loads((out / "edit-plan.json").read_text(encoding="utf-8"))
        self.assertEqual(len(written["scenes"]), len(plan.scenes))
        self.assertIn("rendered_with", written)
        self.assertAlmostEqual(written["total_duration"], plan.total_duration, places=2)
        for scene in written["scenes"]:
            self.assertTrue(scene["evidence"])

    def test_captions_match_the_video(self):
        from democut import captions

        plan, result, out = self._render_short()
        cues = captions.parse_srt(out / "captions.srt")
        self.assertTrue(cues)
        for cue in cues:
            self.assertLessEqual(len(cue.lines), 2)
            self.assertLess(cue.end, plan.total_duration + 0.2)

    def test_unchanged_re_render_hits_the_cache(self):
        clip = make_clip(self.path("tiny.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan = EditPlan(raw, base_dir=self.tmp)
        out = Path(self.tmp) / "out"

        first = render_module.render(plan, out, voice_engine="none", crf=30)
        self.assertEqual(first.report["cache"]["hits"], 0)
        self.assertEqual(first.report["cache"]["misses"], len(plan.scenes))

        second = render_module.render(plan, out, voice_engine="none", crf=30)
        self.assertEqual(second.report["cache"]["hits"], len(plan.scenes))
        self.assertEqual(second.report["cache"]["misses"], 0)

        # Still a real, complete, decodable video -- caching must not corrupt it.
        decoded = ffmpeg.decode_fully(second.final)
        self.assertEqual(decoded["errors"], [])

    def test_changing_one_scene_only_invalidates_that_scene(self):
        clip = make_clip(self.path("tiny.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan = EditPlan(raw, base_dir=self.tmp)
        out = Path(self.tmp) / "out"
        render_module.render(plan, out, voice_engine="none", crf=30)

        raw2 = minimal_plan(clip)
        raw2["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        raw2["scenes"][0]["title"] = "Une toute autre promesse"
        plan2 = EditPlan(raw2, base_dir=self.tmp)
        result2 = render_module.render(plan2, out, voice_engine="none", crf=30)

        self.assertEqual(result2.report["cache"]["misses"], 1)
        self.assertEqual(result2.report["cache"]["hits"], len(plan2.scenes) - 1)

    def test_no_cache_never_reuses_a_segment(self):
        clip = make_clip(self.path("tiny.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan = EditPlan(raw, base_dir=self.tmp)
        out = Path(self.tmp) / "out"
        render_module.render(plan, out, voice_engine="none", crf=30, use_cache=False)
        result = render_module.render(plan, out, voice_engine="none", crf=30, use_cache=False)
        self.assertEqual(result.report["cache"]["hits"], 0)
        self.assertFalse((out / ".cache").exists())

    def test_draft_encode_preset_is_applied(self):
        clip = make_clip(self.path("tiny.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan = EditPlan(raw, base_dir=self.tmp)
        out = Path(self.tmp) / "out"
        result = render_module.render(plan, out, voice_engine="none", crf=35,
                                      encode_preset="ultrafast")
        info = ffmpeg.probe(result.final)
        self.assertEqual(info.video.codec, EXPORT["video_codec"])

    def test_brand_overrides_colours_without_an_explicit_plan_choice(self):
        clip = make_clip(self.path("tiny.mp4"), duration=3.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan = EditPlan(raw, base_dir=self.tmp)
        out = Path(self.tmp) / "out"
        brand = {"colours": {"accent": "#FF6600"}, "voice": {}, "source_label": None}
        result = render_module.render(plan, out, voice_engine="none", crf=30, brand=brand)

        # The accent-coloured progress bar (top strip, filling left to right)
        # must now show the brand's colour, not the preset's own accent.
        moment = min(1.0, plan.total_duration / 2.0)
        data, _, _ = ffmpeg.read_rgb_frame(result.final, moment, crop=(4, 2, 8, 4))
        sampled = ffmpeg.mean_rgb(data)
        self.assertAlmostEqual(sampled[0], 255, delta=20)
        self.assertAlmostEqual(sampled[1], 102, delta=20)
        self.assertAlmostEqual(sampled[2], 0, delta=20)

    def test_brand_explicit_plan_voice_wins_over_brand_defaults(self):
        clip = make_clip(self.path("tiny.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan = EditPlan(raw, base_dir=self.tmp)
        brand = {"colours": {}, "voice": {"name": "Thomas", "rate": 150}, "source_label": None}
        render_module._apply_brand_defaults(plan, brand)
        # voice.name was explicit in the plan: the brand must not touch it.
        self.assertEqual(plan.voice_name, "Jacques")
        self.assertEqual(plan.voice_rate, 180)

    def test_brand_fills_in_an_unset_voice_default(self):
        clip = make_clip(self.path("tiny.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        del raw["voice"]
        plan = EditPlan(raw, base_dir=self.tmp)
        brand = {"colours": {}, "voice": {"name": "Thomas"}, "source_label": None}
        render_module._apply_brand_defaults(plan, brand)
        self.assertEqual(plan.voice_name, "Thomas")

    def test_keep_work_leaves_the_intermediates(self):
        clip = make_clip(self.path("tiny.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan = EditPlan(raw, base_dir=self.tmp)
        out = Path(self.tmp) / "kept"
        render_module.render(plan, out, voice_engine="none", keep_work=True, crf=30)
        self.assertTrue((out / ".work").is_dir())
        self.assertTrue((out / ".work" / "captions.ass").is_file())
        self.assertTrue(any((out / ".work").glob("seg-*.mp4")))


@requires_ffmpeg
class ContactSheetTests(TempDirCase):
    def test_builds_a_sheet_from_a_real_clip(self):
        clip = make_clip(self.path("clip.mp4"), duration=6.0)
        sheet = Path(self.tmp) / "contact-sheet.jpg"
        info = render_module.render_contact_sheet(clip, sheet, columns=3, rows=2)
        self.assertTrue(sheet.is_file())
        self.assertEqual(info["grid"], "3x2")
        self.assertAlmostEqual(info["interval"], 1.0, delta=0.2)
        data, _, _ = ffmpeg.read_gray_frame(sheet, 0)
        self.assertGreater(ffmpeg.gray_stats(data)["stddev"], 5.0)


if __name__ == "__main__":
    unittest.main()
