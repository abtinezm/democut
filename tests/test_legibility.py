"""Phase 5: the proof must fill the frame and stay readable on a phone.

The pipeline used to pass every technical check while producing videos a human
rated unwatchable: a capture letterboxed into a small card, a terminal scene
three quarters empty with 32 px type. These tests pin the numbers.
"""

from __future__ import annotations

import json
import unittest
from unittest.mock import patch
from pathlib import Path

from tests.helpers import (
    TempDirCase,
    make_clip,
    make_image,
    minimal_plan,
    requires_ffmpeg,
)

from democut import ffmpeg, presets, qa as qa_module
from democut import render as render_module
from democut.plan import EditPlan


class CaptionBandTests(unittest.TestCase):
    def test_every_preset_keeps_its_stage_clear_of_the_caption_band(self):
        for name in presets.available():
            preset = presets.load(name)
            band = render_module.caption_band(preset)
            stage = preset["layout"]["stage"]
            with self.subTest(preset=name):
                self.assertLessEqual(
                    stage["y"] + stage["h"], band["top"],
                    "%s: the proof stage runs into the caption band" % name,
                )

    def test_every_preset_stage_is_over_the_qa_area_floor(self):
        for name in presets.available():
            preset = presets.load(name)
            stage = preset["layout"]["stage"]
            frame = preset["output"]["width"] * preset["output"]["height"]
            with self.subTest(preset=name):
                self.assertGreaterEqual(
                    stage["w"] * stage["h"] / float(frame),
                    qa_module.MIN_PROOF_AREA_RATIO,
                )

    def test_every_preset_sets_body_type_above_the_legibility_floor(self):
        # Sizes the renderer reads straight out of the preset. The terminal
        # scene picks its own size at render time and has its own floor.
        for name in presets.available():
            layout = presets.load(name)["layout"]
            terminal = presets.load(name)["terminal"]
            with self.subTest(preset=name):
                for key in ("label_size", "headline_size", "title_size",
                            "subtitle_size"):
                    self.assertGreaterEqual(layout[key], qa_module.MIN_BODY_TEXT_PX,
                                            "%s.%s" % (name, key))
                self.assertGreaterEqual(terminal["min_font_size"],
                                        qa_module.MIN_BODY_TEXT_PX)
                self.assertGreaterEqual(layout["badge_size"],
                                        qa_module.MIN_FINE_PRINT_PX)


class TerminalTypeTests(unittest.TestCase):
    CONFIG = {"mono_advance": 0.6, "line_spacing": 0.55,
              "min_font_size": 40, "max_font_size": 76}

    def fit(self, lines, width=928, height=1096):
        return render_module.fit_terminal_type(lines, width, height, self.CONFIG)

    def test_short_lines_get_big_type(self):
        fitted = self.fit(["$ ls out/", "final.mp4", "qa.json"])
        self.assertEqual(fitted["font_size"], self.CONFIG["max_font_size"])
        self.assertTrue(fitted["fits"])

    def test_type_is_at_least_double_the_old_fixed_32px(self):
        fitted = self.fit(["$ democut doctor", "voix fr : 18", "OK"])
        self.assertGreaterEqual(fitted["font_size"], 64)

    def test_a_long_line_shrinks_the_block_but_never_below_the_floor(self):
        fitted = self.fit(["$ " + "x" * 200])
        self.assertGreaterEqual(fitted["font_size"], self.CONFIG["min_font_size"])

    def test_many_lines_are_limited_by_the_height(self):
        tall = self.fit(["ligne %d" % index for index in range(12)])
        short = self.fit(["ligne 1", "ligne 2"])
        self.assertLess(tall["font_size"], short["font_size"])
        self.assertTrue(tall["fits"])
        self.assertLessEqual(
            len(tall["rows"]) * tall["line_height"], 1096,
            "the block overflows the card it was sized for",
        )

    def test_a_transcript_that_cannot_fit_at_all_is_not_squeezed_in(self):
        fitted = self.fit(["ligne %d" % index for index in range(30)])
        self.assertFalse(fitted["fits"])

    def test_a_line_that_cannot_fit_is_reported_rather_than_shrunk_away(self):
        fitted = self.fit(["motquinesecoupepas" * 12])
        self.assertEqual(fitted["font_size"], self.CONFIG["min_font_size"])
        self.assertFalse(fitted["fits"])

    def test_commands_keep_their_prompt(self):
        class Line(object):
            text = "democut doctor"
            kind = "command"

        self.assertEqual(render_module.terminal_text(Line()), "$ democut doctor")


@requires_ffmpeg
class RenderedLegibilityTests(TempDirCase):
    """One real render per claim, checked on the decoded pixels."""

    def _plan(self, **scene_overrides):
        clip = make_clip(self.path("rush.mp4"), width=1280, height=720,
                         duration=4.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        raw["scenes"][1].update(scene_overrides)
        return EditPlan(raw, base_dir=self.tmp), clip

    def _render(self, plan, name="out"):
        out = Path(self.tmp) / name
        result = render_module.render(plan, out, voice_engine="none", crf=30)
        report = json.loads((out / "render-report.json").read_text(encoding="utf-8"))
        return result, out, report["legibility"]

    def test_a_focus_rectangle_lifts_the_proof_over_the_qa_floor(self):
        plain, _ = self._plan(fit="whole")
        _, _, without = self._render(plain, "plain")
        focused, _ = self._plan(focus={"x": 200, "y": 120, "w": 600, "h": 340})
        _, _, with_focus = self._render(focused, "focused")

        self.assertLess(without["max_proof_area_ratio"],
                        qa_module.MIN_PROOF_AREA_RATIO)
        self.assertGreaterEqual(with_focus["max_proof_area_ratio"],
                                qa_module.MIN_PROOF_AREA_RATIO)

    def test_qa_names_what_is_too_small_about_a_proof(self):
        plain, _ = self._plan(fit="whole")
        _, out, _ = self._render(plain, "plain")
        report = qa_module.run(out / "final.mp4", out, write=False,
                               export_frames=False)
        check = next(c for c in report.checks if c.name == "legibility")
        self.assertEqual(check.status, qa_module.REVIEW)
        self.assertIn("focus", check.detail)

        focused, _ = self._plan(focus={"x": 200, "y": 120, "w": 600, "h": 340})
        _, out, _ = self._render(focused, "focused")
        report = qa_module.run(out / "final.mp4", out, write=False,
                               export_frames=False)
        check = next(c for c in report.checks if c.name == "legibility")
        # Wide enough now, but a 16:9 card in the fallback stays under the
        # height floor, and QA says that instead of passing it.
        self.assertEqual(check.status, qa_module.REVIEW)
        self.assertEqual(check.detail, "proof height under 62% in: proof")

    def test_the_measured_ink_ratio_comes_from_the_decoded_frame(self):
        focused, _ = self._plan(focus={"x": 200, "y": 120, "w": 600, "h": 340})
        _, out, _ = self._render(focused, "focused")
        report = qa_module.run(out / "final.mp4", out, write=False,
                               export_frames=False)
        check = next(c for c in report.checks if c.name == "legibility")
        measured = check.data["measured"]
        self.assertEqual(measured["preview_size"][0], qa_module.PREVIEW_WIDTH)
        self.assertGreaterEqual(measured["ink_area_ratio"],
                                qa_module.MIN_PROOF_INK_RATIO)

    def test_a_report_that_overstates_the_proof_fails_against_the_pixels(self):
        # The declared numbers are the renderer's word. Double the claim in
        # the report and the measured frame must contradict it.
        focused, _ = self._plan(focus={"x": 200, "y": 120, "w": 600, "h": 340})
        _, out, _ = self._render(focused, "focused")
        path = out / "render-report.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["legibility"]["max_proof_area_ratio"] = 0.95
        path.write_text(json.dumps(data), encoding="utf-8")
        report = qa_module.run(out / "final.mp4", out, write=False,
                               export_frames=False)
        check = next(c for c in report.checks if c.name == "legibility")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("claims", check.detail)

    def test_a_render_report_claiming_a_full_frame_proof_is_not_believed(self):
        # The declared numbers are the renderer's word; the measured ones are
        # not. Blank the picture and the check must fail even though the
        # report still says the proof fills half the frame.
        focused, _ = self._plan(focus={"x": 200, "y": 120, "w": 600, "h": 340})
        _, out, _ = self._render(focused, "focused")
        flat = out / "flat.mp4"
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "color=c=0x0E1116:s=1080x1920:r=30:d=3",
                       "-f", "lavfi", "-i", "sine=frequency=330:duration=3",
                       "-c:v", "libx264", "-pix_fmt", "yuv420p",
                       "-c:a", "aac", "-ar", "48000", str(flat)])
        report = qa_module.run(flat, out, write=False, export_frames=False)
        check = next(c for c in report.checks if c.name == "legibility")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("flat fill", check.detail)

    def test_text_under_the_floor_fails_even_with_a_big_proof(self):
        focused, _ = self._plan(focus={"x": 200, "y": 120, "w": 600, "h": 340})
        _, out, _ = self._render(focused, "focused")
        path = out / "render-report.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["legibility"]["min_body_text_px"] = 24
        path.write_text(json.dumps(data), encoding="utf-8")
        report = qa_module.run(out / "final.mp4", out, write=False,
                               export_frames=False)
        check = next(c for c in report.checks if c.name == "legibility")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("24 px", check.detail)

    def test_captions_sitting_on_the_proof_fail(self):
        focused, _ = self._plan(focus={"x": 200, "y": 120, "w": 600, "h": 340})
        _, out, _ = self._render(focused, "focused")
        path = out / "render-report.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["legibility"]["proof_over_caption_band"] = ["proof"]
        path.write_text(json.dumps(data), encoding="utf-8")
        report = qa_module.run(out / "final.mp4", out, write=False,
                               export_frames=False)
        check = next(c for c in report.checks if c.name == "legibility")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("captions", check.detail)

    def test_a_terminal_scene_fills_the_stage_and_is_typed_out(self):
        clip = make_clip(self.path("rush.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        raw["scenes"][1] = {
            "id": "proof", "type": "terminal", "label": "la preuve",
            "lines": [{"text": "democut qa final.mp4", "kind": "command", "at": 0.0},
                      {"text": "streams    ok", "at": 1.6},
                      {"text": "captions   ok", "at": 2.0},
                      {"text": "frames     ok", "at": 2.4},
                      {"text": "QA PASS", "kind": "result", "at": 2.8}],
            "min_duration": 3.6,
            "voice": "Et voici la preuve.", "evidence": "real qa output",
        }
        plan = EditPlan(raw, base_dir=self.tmp)
        result, out, legibility = self._render(plan, "term")

        entry = next(item for item in
                     json.loads((out / "render-report.json").read_text(encoding="utf-8"))
                     ["geometry"] if item["type"] == "terminal")
        self.assertGreaterEqual(entry["font_size"], 64)
        self.assertGreaterEqual(legibility["max_proof_area_ratio"],
                                qa_module.MIN_PROOF_AREA_RATIO)

        # Typed out: the command is incomplete early in the scene and whole
        # later, so the two frames must differ.
        start = entry["start_time"]
        early, _, _ = ffmpeg.read_gray_frame(result.final, start + 0.08,
                                             scale_width=180)
        late, _, _ = ffmpeg.read_gray_frame(result.final, start + 1.4,
                                            scale_width=180)
        self.assertNotEqual(early, late, "the command was not typed progressively")


@requires_ffmpeg
class SplitSceneTests(TempDirCase):
    def test_a_split_scene_shows_both_panels_framed_differently(self):
        clip = make_clip(self.path("rush.mp4"), width=1280, height=720,
                         duration=3.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        raw["scenes"].insert(0, {
            "id": "avant", "type": "split",
            "headline": "Le même rush, cadré",
            "panels": [
                {"source": clip, "at": "00:00:01.000", "label": "rush brut",
                 "fit": "contain"},
                {"source": clip, "at": "00:00:01.000", "label": "recadré",
                 "fit": "fill", "focus": {"x": 300, "y": 200, "w": 400, "h": 220}},
            ],
            "voice": "Deux cadrages du même instant.",
            "evidence": "same frame of the test clip, framed two ways",
        })
        plan = EditPlan(raw, base_dir=self.tmp)
        out = Path(self.tmp) / "out"
        result = render_module.render(plan, out, voice_engine="none", crf=30)

        report = json.loads((out / "render-report.json").read_text(encoding="utf-8"))
        entry = next(item for item in report["geometry"] if item["type"] == "split")
        self.assertEqual(len(entry["panels"]), 2)
        self.assertGreater(entry["content"]["h"], 800)

        data, _, _ = ffmpeg.read_gray_frame(result.final,
                                            entry["start_time"] + entry["duration"] / 2)
        self.assertGreater(ffmpeg.gray_stats(data)["stddev"], 8.0)

    def test_a_terminal_scene_too_dense_to_read_is_refused(self):
        clip = make_clip(self.path("rush.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        raw["scenes"][1] = {
            "id": "proof", "type": "terminal",
            "lines": [{"text": "ligne de sortie numero %d" % index}
                      for index in range(30)],
            "voice": "Et voici la preuve.", "evidence": "real output",
        }
        plan = EditPlan(raw, base_dir=self.tmp)
        with self.assertRaises(render_module.RenderError) as caught:
            render_module.render(plan, Path(self.tmp) / "dense",
                                 voice_engine="none", crf=30)
        self.assertIn("Split it into two scenes", str(caught.exception))


class SplitPlanTests(TempDirCase):
    def test_a_split_needs_exactly_two_panels(self):
        clip = make_clip(self.path("rush.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["scenes"].insert(0, {
            "id": "avant", "type": "split",
            "panels": [{"source": clip, "label": "seul"}],
            "voice": "Un seul panneau.", "evidence": "test",
        })
        with self.assertRaises(Exception) as caught:
            EditPlan(raw, base_dir=self.tmp)
        self.assertIn("two panels", str(caught.exception))


@requires_ffmpeg
class ContentBoxTests(TempDirCase):
    def test_a_uniform_frame_has_no_content_box(self):
        path = self.path("flat.png")
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "color=c=0x101010:s=320x240:d=1",
                       "-frames:v", "1", "-update", "1", path])
        data, width, height = ffmpeg.read_gray_frame(path, 0)
        self.assertIsNone(ffmpeg.content_bbox(data, width, height))

    def test_the_box_bounds_what_was_drawn(self):
        image = make_image(self.path("picture.png"), 320, 240)
        data, width, height = ffmpeg.read_gray_frame(image, 0)
        box = ffmpeg.content_bbox(data, width, height)
        self.assertIsNotNone(box)
        self.assertLessEqual(box["x"] + box["w"], width)
        self.assertLessEqual(box["y"] + box["h"], height)


class MotionReviewGateTests(unittest.TestCase):
    def check_motion(self, proof, geometry=None):
        declared = {
            "engine": "motion", "frame": [1080, 1920],
            "stage": {"x": 40, "y": 210, "w": 910, "h": 1264},
            "min_body_text_px": 68, "min_fine_print_px": 28,
            "caption_band": {"top": 1232, "bottom": 1404},
            "max_proof_area_ratio": 0.55, "proof_scenes": proof,
        }
        report = qa_module.Report(Path("final.mp4"))
        with patch.object(ffmpeg, "read_gray_frame", return_value=(b"", 360, 500)), patch.object(
                ffmpeg, "content_bbox", return_value={"x": 0, "y": 0, "w": 360, "h": 500}):
            qa_module._check_legibility(report, Path("final.mp4"),
                                       {"legibility": declared, "geometry": geometry or []}, 2.0)
        return report.checks[0]

    def test_a_large_proof_does_not_hide_an_undersized_hook(self):
        check = self.check_motion([
            {"scene": "hook", "height_ratio": 0.54},
            {"scene": "proof", "height_ratio": 0.6583},
        ])
        self.assertEqual(check.status, qa_module.REVIEW)
        self.assertIn("hook", check.detail)
        self.assertIn("62%", check.detail)

    def test_an_artifact_without_a_focus_cannot_claim_caption_clearance(self):
        check = self.check_motion([{"scene": "artifact", "height_ratio": 0.6583}], [{
            "scene": "artifact", "type": "artifact", "content": {
                "x": 40, "y": 210, "w": 910, "h": 1264},
        }])
        self.assertEqual(check.status, qa_module.REVIEW)
        self.assertIn("caption clearance unverified", check.detail)

    def test_a_tall_proof_with_a_focus_keeps_its_pass(self):
        check = self.check_motion([{"scene": "proof", "height_ratio": 0.6583}], [{
            "scene": "proof", "type": "capture", "content": {
                "x": 40, "y": 210, "w": 910, "h": 1264},
            "focus_on_screen": {"x": 77, "y": 300, "w": 800, "h": 700},
        }])
        self.assertEqual(check.status, qa_module.PASS, check.detail)


if __name__ == "__main__":
    unittest.main()
