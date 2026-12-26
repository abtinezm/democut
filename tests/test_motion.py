"""The Remotion motion engine: props generation, timeline, engine selection.

These tests never start Node. They exercise the Python half of the engine --
the half that decides what the video says and that writes the numbers QA
re-checks on the decoded frame -- and they simulate Windows for the parts that
cannot run on this machine.
"""

from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path

from tests.helpers import (EnvironmentCase, TempDirCase, make_clip, make_image,
                           minimal_plan, requires_ffmpeg)

from democut import camera, cli, fontmetrics, motion, node, presets, stage, terminal_type
from democut import platform_support as plat
from democut import voice as voice_module
from democut.plan import EditPlan


def build_plan(case, **overrides) -> EditPlan:
    source = make_clip(case.path("rush.mp4"), width=1280, height=720, duration=6.0)
    raw = minimal_plan(source, **overrides)
    plan_path = Path(case.path("edit-plan.json"))
    plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return EditPlan.load(str(plan_path))


def build_whole_plan(case) -> EditPlan:
    """The same, asking for all of the wide recording: no automatic focus."""
    raw = minimal_plan(make_clip(case.path("rush.mp4"), width=1280, height=720, duration=6.0))
    raw["scenes"][1]["fit"] = "whole"
    return write_plan(case, raw)


def write_plan(case, raw) -> EditPlan:
    path = Path(case.path("written-plan.json"))
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return EditPlan.load(str(path))


def build_props(case, plan: EditPlan, preset_name: str = "studio", library=None):
    """Everything `democut render --engine motion` builds, minus Remotion.

    The voice engine is ``none`` on purpose: the caption timings then come from
    the reading-speed estimate, which is the path CI takes and the one that
    must keep producing well-formed word timings.
    """
    preset = presets.load(preset_name)
    track = voice_module.synthesize_plan(plan, Path(case.path("voice")),
                                         engine_name="none")
    transitions = motion.resolve_motion_timeline(plan, preset)
    pops = motion.caption_pops(plan, preset, track)
    staging = stage.Staging(Path(case.path("public")))
    work = Path(case.path("work"))
    work.mkdir(parents=True, exist_ok=True)
    return stage.build(plan, preset, transitions, pops, staging, work, library)


# --------------------------------------------------------------------------
# Easing and pose tracks
# --------------------------------------------------------------------------

class LineFittingTests(unittest.TestCase):
    def fit(self, runs, width, size=132, lines=2):
        return fontmetrics.fit_runs(stage.runs_of(runs), width, size, 56, lines,
                                    stage.TRACKING, {"accent": stage.ACCENT_SCALE})

    def test_a_long_title_drops_a_size_rather_than_overflowing(self):
        lines, size = self.fit("Personne ne lit ton *écran* aujourd'hui", 850)
        self.assertLessEqual(len(lines), 2)
        self.assertTrue(56 <= size < 132, size)

    def test_a_short_title_keeps_its_full_size(self):
        lines, size = self.fit("Ta démo", 850)
        self.assertEqual((len(lines), size), (1, 132))


class PoseTrackTests(unittest.TestCase):
    def film(self, hold=0, frames=90):
        return camera.film([camera.Shot(0, 1.0, 0.0, 0.0), camera.Shot(30, 1.3, -40.0, 12.0)],
                           frames, hold, 30,
                           lambda scale, x, y: {"scale": scale, "x": x, "y": y})

    def test_keyframes_start_and_end_on_the_scene(self):
        poses = self.film()
        ats = [pose["at"] for pose in poses]
        self.assertEqual((ats[0], ats[-1]), (0, 89))
        self.assertEqual(ats, sorted(set(ats)))
        self.assertAlmostEqual(poses[0]["scale"], 1.0, places=2)

    def test_a_punch_in_lands_without_wobbling_the_proof(self):
        poses = self.film()
        self.assertGreater(poses[-1]["scale"], 1.28)
        self.assertLess(max(pose["scale"] for pose in poses), 1.3 * (1 + camera.MAX_CREEP) + 0.02)

    def test_mask_hold_keeps_the_first_keyframes_identical(self):
        poses = self.film(hold=stage.MASK_HOLD_FRAMES)
        held = [pose for pose in poses if pose["at"] <= stage.MASK_HOLD_FRAMES]
        self.assertGreater(len(held), 0)
        for frame in range(stage.MASK_HOLD_FRAMES + 1):
            pose = camera.pose_at(poses, frame)
            for key in ("scale", "x", "y"):
                self.assertAlmostEqual(pose[key], poses[0][key], places=6)

    def test_pose_at_matches_linear_interpolation(self):
        poses = [{"at": 0, "scale": 1.0, "x": 0.0, "y": 0.0},
                 {"at": 10, "scale": 2.0, "x": 10.0, "y": -10.0}]
        middle = camera.pose_at(poses, 5)
        self.assertAlmostEqual(middle["scale"], 1.5)
        self.assertAlmostEqual(middle["x"], 5.0)
        self.assertAlmostEqual(middle["y"], -5.0)
        # Clamped outside the track, the way Remotion's interpolate() is.
        self.assertAlmostEqual(camera.pose_at(poses, -4)["scale"], 1.0)
        self.assertAlmostEqual(camera.pose_at(poses, 99)["scale"], 2.0)


# --------------------------------------------------------------------------
# Transitions and the timeline they shorten
# --------------------------------------------------------------------------

class TransitionTests(TempDirCase):
    @requires_ffmpeg
    def test_frames_stay_inside_the_brief_window(self):
        plan = build_plan(self)
        preset = presets.load("studio")
        motion.resolve_motion_timeline(plan, preset)
        specs = motion.transition_plan(plan, preset)
        self.assertEqual(len(specs), len(plan.scenes) - 1)
        for spec in specs:
            self.assertGreaterEqual(spec["durationInFrames"],
                                    motion.MIN_TRANSITION_FRAMES)
            self.assertLessEqual(spec["durationInFrames"],
                                 motion.MAX_TRANSITION_FRAMES)

    @requires_ffmpeg
    def test_kinds_alternate_and_come_from_the_preset(self):
        plan = build_plan(self)
        preset = presets.load("terminal")
        motion.resolve_motion_timeline(plan, preset)
        specs = motion.transition_plan(plan, preset)
        allowed = set(preset["motion"]["transitions"])
        self.assertTrue(all(spec["kind"] in allowed for spec in specs))
        if len(specs) > 1:
            self.assertNotEqual(specs[0]["kind"], specs[1]["kind"])

    @requires_ffmpeg
    def test_overlaps_shorten_the_timeline_by_exactly_their_length(self):
        plan = build_plan(self)
        preset = presets.load("studio")
        specs = motion.resolve_motion_timeline(plan, preset)
        overlap = sum(spec["durationInFrames"] for spec in specs) / 30.0
        naive = sum(scene.duration for scene in plan.scenes)
        self.assertAlmostEqual(plan.total_duration, naive - overlap, places=5)
        # Every scene still starts where the one before it is still playing.
        for before, after in zip(plan.scenes, plan.scenes[1:]):
            self.assertLess(after.start_time, before.start_time + before.duration)
            self.assertGreater(after.start_time, before.start_time)

    @requires_ffmpeg
    def test_a_transition_never_outlasts_half_its_shorter_neighbour(self):
        plan = build_plan(self)
        preset = presets.load("studio")
        motion.resolve_motion_timeline(plan, preset)
        plan.scenes[1].duration = 0.4            # a deliberately tiny scene
        for spec in motion.transition_plan(plan, preset):
            self.assertLessEqual(spec["durationInFrames"], 14)


# --------------------------------------------------------------------------
# Props generation
# --------------------------------------------------------------------------

class PropsTests(TempDirCase):
    @requires_ffmpeg
    def test_props_match_the_typescript_contract(self):
        plan = build_plan(self)
        built = build_props(self, plan)
        props = built.props
        self.assertEqual(props["schema"], stage.SCHEMA)
        self.assertEqual(props["output"],
                         {"width": 1080, "height": 1920, "fps": 30,
                          "durationInFrames": int(round(plan.total_duration * 30))})
        self.assertEqual([scene["id"] for scene in props["scenes"]],
                         [scene.id for scene in plan.scenes])
        for scene in props["scenes"]:
            self.assertIn(scene["type"],
                          ("capture", "artifact", "terminal", "split", "title", "cta"))
            self.assertGreaterEqual(scene["durationInFrames"], 2)
        self.assertEqual([scene["opening"] for scene in props["scenes"]],
                         [True, False, False])
        self.assertTrue(props["scenes"][-1]["wordmark"])
        self.assertEqual(props["scenes"][-1]["repo"], plan.repo)
        # Serialisable, because it is handed to `npx remotion render --props`.
        json.dumps(props, ensure_ascii=False)

    @requires_ffmpeg
    def test_scene_start_frames_follow_the_overlapping_timeline(self):
        plan = build_plan(self)
        built = build_props(self, plan)
        for scene, raw in zip(built.props["scenes"], plan.scenes):
            self.assertEqual(scene["from"], int(round(raw.start_time * 30)))

    @requires_ffmpeg
    def test_media_is_staged_under_an_ascii_name(self):
        plan = build_plan(self)
        built = build_props(self, plan)
        capture = next(scene for scene in built.props["scenes"]
                       if scene["type"] == "capture")
        src = capture["media"]["src"]
        self.assertTrue(src.startswith("media/"))
        self.assertTrue(all(ord(char) < 128 for char in src))
        self.assertTrue((Path(self.path("public")) / src).is_file())

    @requires_ffmpeg
    def test_caption_pops_carry_word_timings_in_order(self):
        built = build_props(self, build_plan(self))
        pops = built.props["captions"]
        self.assertTrue(pops)
        for pop in pops:
            self.assertTrue(1 <= len(pop["words"]) <= 3, pop["words"])
            self.assertGreaterEqual(pop["size"], 72)
            for word in pop["words"]:
                self.assertLess(word["from"], word["to"])
            for before, after in zip(pop["words"], pop["words"][1:]):
                self.assertLessEqual(before["to"], after["from"])
            self.assertGreaterEqual(pop["words"][0]["from"], pop["from"])
            self.assertEqual(pop["tones"][0]["at"], pop["from"])
        for before, after in zip(pops, pops[1:]):
            self.assertLessEqual(before["from"] + before["durationInFrames"], after["from"])

    @requires_ffmpeg
    def test_every_burned_string_clears_the_legibility_floor(self):
        from democut import qa as qa_module

        plan = build_plan(self)
        built = build_props(self, plan)
        report = built.legibility
        self.assertGreaterEqual(report["min_body_text_px"],
                                qa_module.MIN_BODY_TEXT_PX)
        self.assertGreaterEqual(report["min_fine_print_px"] or 10 ** 6,
                                qa_module.MIN_FINE_PRINT_PX)
        self.assertEqual(report["proof_over_caption_band"], [])

    @requires_ffmpeg
    def test_a_terminal_proof_fills_the_frame(self):
        from democut import qa as qa_module

        source = make_clip(self.path("rush.mp4"), duration=3.0)
        raw = minimal_plan(source)
        raw["scenes"][1] = {
            "id": "sortie",
            "type": "terminal",
            "lines": ["$ democut render", "final.mp4"],
            "voice": "Une commande, et la vidéo sort.",
            "evidence": "test fixture",
        }
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        self.assertGreaterEqual(built.legibility["max_proof_area_ratio"],
                                qa_module.MIN_PROOF_AREA_RATIO)
        self.assertGreaterEqual(built.legibility["proof_height_ratio"], 0.65)

    @requires_ffmpeg
    def test_a_sixteen_by_nine_capture_reports_its_real_share_of_the_frame(self):
        # It cannot fill two thirds of a vertical frame without losing its
        # sides. The report says so rather than padding the card until the
        # number looks right; QA then withholds the pass for such a plan.
        plan = build_whole_plan(self)
        built = build_props(self, plan)
        ratio = built.legibility["max_proof_area_ratio"]
        self.assertGreater(ratio, 0.2)
        self.assertLess(ratio, 0.4)

    @requires_ffmpeg
    def test_the_proof_window_respects_the_tiktok_safe_zones(self):
        plan = build_whole_plan(self)
        built = build_props(self, plan)
        safe = built.legibility["safe_zones"]
        for scene in built.props["scenes"]:
            box = scene.get("window")
            if not box:
                continue
            self.assertGreaterEqual(box["y"], safe["top"])
            self.assertLessEqual(box["y"] + box["h"], 1920 - safe["bottom"])
        caption = built.props["caption"]
        self.assertLessEqual(caption["top"] + caption["lineHeight"], 1920 - safe["bottom"])

    @requires_ffmpeg
    def test_everything_readable_stops_before_the_action_rail(self):
        # TikTok's buttons cover the right 12% of the frame.
        rail = 1080 * 0.88
        for name in presets.available():
            built = build_props(self, build_plan(self), name)
            column = built.props["column"]
            self.assertLessEqual(column["x"] + column["w"], rail, name)
            for scene in built.props["scenes"]:
                window = scene.get("window")
                if window:
                    self.assertLessEqual(window["x"] + window["w"], rail)
                    self.assertGreaterEqual(window["x"], column["x"])

    @requires_ffmpeg
    def test_a_focus_is_zoomed_until_the_window_is_full_height(self):
        source = make_clip(self.path("wide.mp4"), width=1920, height=1200, duration=6.0)
        raw = minimal_plan(source)
        raw["scenes"][1].pop("masks", None)
        raw["scenes"][1]["focus"] = {"x": 420, "y": 100, "w": 640, "h": 520}
        plan_path = Path(self.path("focus-plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        built = build_props(self, EditPlan.load(str(plan_path)))
        scene = next(item for item in built.props["scenes"]
                     if item["type"] == "capture")
        self.assertGreaterEqual(scene["window"]["h"] / 1920.0,
                                stage.TARGET_WINDOW_HEIGHT_RATIO)
        # The whole focus is inside the window at the end of the push-in: the
        # zoom fills the frame, it does not cut the text it is showing.
        end = scene["poses"][-1]
        content_w = scene["window"]["w"]
        scale = scene["media"]["width"] / 1920.0
        left = scene["media"]["offsetX"] + 420 * scale
        right = left + 640 * scale
        centre = content_w / 2.0
        self.assertGreaterEqual(centre + (left - centre) * end["scale"] + end["x"], -1)
        self.assertLessEqual(centre + (right - centre) * end["scale"] + end["x"],
                             content_w + 1)

    @requires_ffmpeg
    def test_a_wide_capture_fills_the_window_when_the_plan_names_no_focus(self):
        built = build_props(self, build_plan(self))
        scene = next(item for item in built.props["scenes"] if item["type"] == "capture")
        self.assertGreaterEqual(scene["window"]["h"] / 1920.0, stage.TARGET_WINDOW_HEIGHT_RATIO)
        self.assertEqual([said for said in built.warnings if "frame height" in said], [])

    @requires_ffmpeg
    def test_a_window_that_falls_short_is_reported(self):
        built = build_props(self, build_whole_plan(self))
        self.assertTrue(any("frame height" in warning for warning in built.warnings),
                        built.warnings)

    def test_a_window_arrives_by_moving_and_never_by_fading(self):
        # A fade under a wipe or a slide shows a grey ghost of the card, and on
        # the hook it opens the video on an empty background.
        source = (Path(motion.__file__).resolve().parent.parent / "motion" / "src"
                  / "components" / "WindowFrame.tsx").read_text(encoding="utf-8")
        self.assertNotIn("opacity:", source)

    def test_highlighted_caption_words_never_touch_their_neighbours(self):
        # Hermes' review caught "Lebadge du compte": the highlighted word had
        # closed the space before it. The gap between two words has to be wider
        # than what the pop adds to each side of the longest word.
        source = (Path(motion.__file__).resolve().parent.parent / "motion" / "src"
                  / "components" / "Captions.tsx").read_text(encoding="utf-8")
        for name in ("WORD_GAP", "WORD_PADDING"):
            drawn = float(re.search(name + r" = ([0-9.]+)", source).group(1))
            # Python measures a line with the numbers the component draws with.
            self.assertEqual(drawn, getattr(stage, name))
        self.assertGreater(stage.WORD_GAP, 0)

    def test_a_highlight_never_starts_narrower_than_its_word(self):
        # The word turns to the block's ink on the same frame, so a block that
        # grew from 80% left "éléphone" on screen: the first letter was ink on ink.
        source = (Path(motion.__file__).resolve().parent.parent / "motion" / "src"
                  / "components" / "Captions.tsx").read_text(encoding="utf-8")
        start, end = re.search(
            r"scale: `\$\{interpolate\(hop, \[0, 1\], \[([0-9.]+), ([0-9.]+)\]\)\} 1`",
            source).groups()
        self.assertGreaterEqual(float(start), 1.0)
        self.assertEqual(float(end), 1.0)

    @requires_ffmpeg
    def test_the_finished_framing_fills_the_window_after_the_cut(self):
        source = make_clip(self.path("wide.mp4"), width=1920, height=1200, duration=6.0)
        raw = minimal_plan(source)
        raw["scenes"][0] = {
            "id": "hook", "type": "split", "headline": "Personne ne lit ça",
            "min_duration": 1.6, "voice": "Coupez !", "evidence": "test",
            "panels": [
                {"source": source, "at": 1.0, "label": "AVANT", "fit": "contain"},
                {"source": source, "at": 1.0, "label": "APRÈS", "fit": "fill",
                 "focus": {"x": 400, "y": 300, "w": 660, "h": 600}},
            ],
        }
        built = build_props(self, write_plan(self, raw), "democut")
        hook = built.props["scenes"][0]
        self.assertEqual(hook["type"], "versus")
        before, after = hook["before"]["box"], hook["window"]
        self.assertGreater(after["w"] * after["h"], 2 * before["w"] * before["h"])
        self.assertGreaterEqual(after["h"] / 1920.0, stage.TARGET_WINDOW_HEIGHT_RATIO)
        # The raw frame keeps its own shape: no black bands.
        self.assertAlmostEqual(before["w"] / float(before["h"]), 1.6, delta=0.03)
        # Everything the hook promises has happened by a second and a half.
        self.assertLessEqual(hook["cutAt"] + hook["cutFrames"], 45)
        self.assertNotEqual(hook["before"]["tone"], hook["tone"])
        stamps = [(" ".join(item["lines"]), item["at"]) for item in hook["overlays"]
                  if item["kind"] == "sticker"]
        self.assertEqual([text for text, _ in stamps], ["AVANT", "APRÈS"])
        self.assertLess(stamps[0][1], hook["cutAt"])
        self.assertTrue(hook["cutAt"] <= stamps[1][1] <= 45, stamps)

    @requires_ffmpeg
    def test_a_focus_rectangle_lands_clear_of_the_caption_band(self):
        source = make_clip(self.path("app.mp4"), width=1280, height=720, duration=6.0)
        raw = minimal_plan(source)
        raw["scenes"][1]["focus"] = {"x": 200, "y": 100, "w": 800, "h": 300}
        raw["scenes"][1]["fit"] = "fill"
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        entry = next(item for item in built.geometry
                     if item.get("focus_on_screen"))
        band = built.legibility["caption_band"]
        rect = entry["focus_on_screen"]
        self.assertLessEqual(rect["y"] + rect["h"], band["top"])
        self.assertGreaterEqual(rect["y"], 0)

    @requires_ffmpeg
    def test_clicks_become_cursor_events_and_a_highlight_ring(self):
        source = make_clip(self.path("app.mp4"), width=1280, height=720, duration=6.0)
        raw = minimal_plan(source)
        raw["scenes"][1]["focus"] = {"x": 200, "y": 100, "w": 800, "h": 300}
        raw["scenes"][1]["fit"] = "fill"
        raw["scenes"][1]["clicks"] = [{"at": 0.5, "x": 400, "y": 220}]
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        capture = next(scene for scene in built.props["scenes"]
                       if scene["type"] == "capture")
        self.assertEqual(len(capture["media"]["clicks"]), 1)
        self.assertEqual(capture["media"]["clicks"][0]["at"], 15)
        self.assertIsNotNone(capture["media"]["highlight"])

    @requires_ffmpeg
    def test_no_proof_scene_is_ever_still_for_long(self):
        built = build_props(self, build_plan(self))
        fps = 30.0
        for scene in built.props["scenes"]:
            moves = [pulse["at"] for pulse in scene["pulses"]]
            moves += [item["at"] for item in scene["overlays"]]
            poses = scene.get("poses") or []
            moves += [after["at"] for before, after in zip(poses, poses[1:])
                      if abs(after["scale"] - before["scale"]) > 0.004
                      or abs(after["x"] - before["x"]) > 2 or abs(after["y"] - before["y"]) > 2]
            moves += [scene["durationInFrames"]]
            moves.sort()
            quiet = max(b - a for a, b in zip([0] + moves, moves))
            self.assertLessEqual(quiet / fps, 1.8, scene["id"])


class MaskProjectionTests(TempDirCase):
    """The invariant QA depends on: its arithmetic must find the drawn mask."""

    @requires_ffmpeg
    def test_qa_recovers_the_drawn_mask_rectangle(self):
        source = make_clip(self.path("app.mp4"), width=1280, height=720, duration=6.0)
        raw = minimal_plan(source)
        raw["scenes"][1]["focus"] = {"x": 200, "y": 100, "w": 800, "h": 300}
        raw["scenes"][1]["fit"] = "fill"
        raw["scenes"][1]["masks"] = [{"x": 900, "y": 120, "w": 260, "h": 40}]
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)

        entry = next(item for item in built.geometry if item.get("masks"))
        scene = next(item for item in built.props["scenes"]
                     if item["id"] == entry["scene"])
        projection = entry["projection"]
        mask = entry["masks"][0]

        # Exactly the arithmetic in democut.qa._check_masks.
        factor = projection["scale"]
        origin_x, origin_y = projection["zoom_origin"]
        offset_x, offset_y = projection["offset"]
        expected_x = offset_x + (mask["x"] - origin_x) * factor
        expected_y = offset_y + (mask["y"] - origin_y) * factor

        # Where the mask is really drawn: inside the media layer, under the
        # pose held at the frame QA samples.
        drawn = scene["media"]["masks"][0]
        pose = camera.pose_at(scene["poses"],
                              int(round(min(0.5, plan.scenes[1].duration / 2) * 30)))
        centre_x = projection["clip_size"][0] / 2.0
        centre_y = projection["clip_size"][1] / 2.0
        media_x = scene["media"]["offsetX"] + drawn["x"]
        media_y = scene["media"]["offsetY"] + drawn["y"]
        real_x = offset_x + centre_x + (media_x - centre_x) * pose["scale"] + pose["x"]
        real_y = offset_y + centre_y + (media_y - centre_y) * pose["scale"] + pose["y"]

        self.assertAlmostEqual(expected_x, real_x, delta=1.0)
        self.assertAlmostEqual(expected_y, real_y, delta=1.0)
        self.assertAlmostEqual(mask["w"] * factor,
                               drawn["w"] * pose["scale"], delta=1.0)

    @requires_ffmpeg
    def test_a_masked_scene_holds_its_pose_past_the_qa_sample(self):
        source = make_clip(self.path("app.mp4"), width=1280, height=720, duration=6.0)
        raw = minimal_plan(source)
        raw["scenes"][1]["masks"] = [{"x": 900, "y": 120, "w": 260, "h": 40}]
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        scene = next(item for item in built.props["scenes"]
                     if item["type"] == "capture")
        sample = int(round(min(0.5, plan.scenes[1].duration / 2) * 30))
        self.assertLess(sample, stage.MASK_HOLD_FRAMES)
        self.assertTrue(scene["steady"], "the card must not breathe either")
        self.assertFalse([at for at in scene["shakes"] if at <= sample])
        held = camera.pose_at(scene["poses"], sample)
        for key in ("scale", "x", "y"):
            self.assertAlmostEqual(held[key], scene["poses"][0][key], places=6)


# --------------------------------------------------------------------------
# Terminal fitting
# --------------------------------------------------------------------------

class TerminalFittingTests(unittest.TestCase):
    def setUp(self):
        self.config = presets.load("studio")["motion"]["terminal"]

    def test_column_alignment_survives_verbatim(self):
        lines = ["$ democut doctor", "filters    : ok", "encoder    : ok"]
        fitted = terminal_type.fit_terminal_block(lines, 820, 900, self.config)
        self.assertFalse(fitted["wrapped"])
        self.assertEqual([row["text"] for row in fitted["rows"]], lines)

    def test_a_broken_line_keeps_every_character_but_the_break(self):
        line = "filters    : all required present"
        rows = terminal_type.wrap_terminal(line, 22)
        self.assertGreater(len(rows), 1)
        self.assertTrue(all(len(row) <= 22 for row in rows), rows)
        self.assertTrue(rows[0].startswith("filters    : "), rows)
        self.assertEqual(" ".join([rows[0]] + [row.strip() for row in rows[1:]]),
                         line)

    def test_wrapped_rows_are_balanced_and_marked_as_continuations(self):
        rows = terminal_type.wrap_terminal("$ python -m unittest tests.test_cache ok", 38)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[1].startswith(terminal_type.CONTINUATION_INDENT))
        self.assertGreater(len(rows[1].split()), 1, "an orphan word: %r" % rows)

    def test_a_short_transcript_fills_its_window(self):
        # Hermes' review: a few lines set small in the top third of a tall
        # window. They are broken and enlarged until they cover it.
        lines = ["$ democut render plan.json", "final.mp4   1080x1920",
                 "captions.srt   cover.png", "qa.json"]
        fitted = terminal_type.fit_terminal_block(lines, 820, 900, self.config)
        self.assertGreaterEqual(fitted["font_size"], 56)
        self.assertGreaterEqual(terminal_type._fill(fitted, 900), 0.45)
        self.assertTrue(fitted["fits"])

    def test_a_line_too_long_for_the_floor_wraps_rather_than_shrinking(self):
        # Below the floor the text stops being readable on a phone, so the
        # line is broken at a word boundary instead.
        line = "$ python -m unittest tests.test_cache --verbose --failfast"
        fitted = terminal_type.fit_terminal_block([line], 888, 900, self.config)
        self.assertTrue(fitted["wrapped"])
        self.assertGreaterEqual(fitted["font_size"],
                                int(self.config["min_font_size"]))
        self.assertTrue(fitted["fits"])

    def test_an_unbreakably_long_line_falls_back_to_wrapping(self):
        line = "x" * 400
        fitted = terminal_type.fit_terminal_block([line], 888, 900, self.config)
        self.assertTrue(fitted["wrapped"] or not fitted["fits"])

    def test_a_row_never_starts_with_french_punctuation(self):
        self.assertEqual(terminal_type.wrap_terminal("CHANGELOG.md : 11 lignes", 16),
                         ["CHANGELOG.md :", "  11 lignes"])

    def test_the_floor_is_never_crossed_silently(self):
        fitted = terminal_type.fit_terminal_block(["line"] * 200, 888, 900, self.config)
        self.assertFalse(fitted["fits"])
        self.assertGreaterEqual(fitted["font_size"],
                                int(self.config["min_font_size"]))


class TerminalSceneTests(TempDirCase):
    @requires_ffmpeg
    def test_rows_reveal_in_a_strictly_rising_order(self):
        source = make_clip(self.path("rush.mp4"), duration=4.0)
        raw = minimal_plan(source)
        raw["scenes"].insert(2, {
            "id": "sortie",
            "type": "terminal",
            "label": "la sortie",
            "lines": [
                {"text": "democut render plan.json", "kind": "command", "at": 0.0},
                {"text": "final.mp4", "kind": "result", "at": 1.0},
                {"text": "captions.srt", "at": 1.0},
            ],
            "voice": "Une commande, et le dossier est complet.",
            "evidence": "democut/render.py DELIVERABLES",
        })
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        scene = next(item for item in built.props["scenes"]
                     if item["type"] == "terminal")
        ats = [row["at"] for row in scene["rows"]]
        self.assertEqual(ats, sorted(ats))
        self.assertEqual(len(ats), len(set(ats)), "Remotion needs rising stops")
        self.assertTrue(scene["rows"][0]["typed"])
        self.assertFalse(scene["rows"][-1]["typed"])

    @requires_ffmpeg
    def test_every_terminal_in_a_video_shares_one_type_scale(self):
        source = make_clip(self.path("rush.mp4"), duration=4.0)
        raw = minimal_plan(source)
        raw["scenes"].insert(2, {
            "id": "court",
            "type": "terminal",
            "lines": ["$ ls", "out/"],
            "voice": "Une commande courte, et sa sortie.",
            "evidence": "test fixture",
        })
        raw["scenes"].insert(3, {
            "id": "long",
            "type": "terminal",
            "lines": ["$ python -m unittest tests.test_cache", "OK"],
            "voice": "Une commande bien plus longue, et la sienne.",
            "evidence": "test fixture",
        })
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        sizes = {scene["fontSize"] for scene in built.props["scenes"]
                 if scene["type"] == "terminal"}
        self.assertEqual(len(sizes), 1, "terminal type scale is not consistent")

    @requires_ffmpeg
    def test_the_text_block_stays_above_the_caption_band(self):
        source = make_clip(self.path("rush.mp4"), duration=4.0)
        raw = minimal_plan(source)
        raw["scenes"].insert(2, {
            "id": "sortie",
            "type": "terminal",
            "lines": ["ligne %d" % index for index in range(8)],
            "voice": "Huit lignes de sortie, lisibles jusqu'en bas.",
            "evidence": "test fixture",
        })
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        entry = next(item for item in built.geometry if item["type"] == "terminal")
        band = built.legibility["caption_band"]
        self.assertLessEqual(entry["ink"]["y"] + entry["ink"]["h"], band["top"])


# --------------------------------------------------------------------------
# Window framing
# --------------------------------------------------------------------------

class FramingTests(TempDirCase):
    @requires_ffmpeg
    def test_a_tall_document_is_drifted_through_rather_than_shrunk(self):
        # Filling the card costs 30% of its height, which is the rest of the
        # file rather than spare margin -- so the drift travels down it.
        image = make_image(self.path("doc.png"), width=900, height=1600)
        raw = minimal_plan(make_clip(self.path("rush.mp4"), duration=3.0))
        raw["scenes"][1] = {
            "id": "artefact",
            "type": "artifact",
            "source": image,
            "min_duration": 7.0,
            "voice": "Le fichier produit, à l'image, du début à la fin.",
            "evidence": "test fixture",
        }
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        scene = next(item for item in built.props["scenes"]
                     if item["type"] == "artifact")
        self.assertEqual(scene["window"]["w"],
                         presets.load("studio")["motion"]["window"]["w"])
        poses = scene["poses"]
        self.assertGreater(poses[0]["y"], 40)
        self.assertLess(poses[-1]["y"], -40)
        self.assertAlmostEqual(poses[0]["scale"], 1.0)
        self.assertAlmostEqual(poses[-1]["scale"], 1.0)

    @requires_ffmpeg
    def test_a_document_too_tall_to_cover_gets_a_narrow_card(self):
        image = make_image(self.path("doc.png"), width=900, height=2400)
        raw = minimal_plan(make_clip(self.path("rush.mp4"), duration=3.0))
        raw["scenes"][1] = {
            "id": "artefact",
            "type": "artifact",
            "source": image,
            "fit": "whole",
            "voice": "Le fichier produit, à l'image.",
            "evidence": "test fixture",
        }
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        scene = next(item for item in built.props["scenes"]
                     if item["type"] == "artifact")
        preset_window = presets.load("studio")["motion"]["window"]
        self.assertLess(scene["window"]["w"], preset_window["w"])
        # The picture reaches both edges of the card it was given.
        self.assertLessEqual(abs(scene["media"]["offsetX"]), 2)

    @requires_ffmpeg
    def test_a_landscape_capture_gets_a_short_card_not_black_bands(self):
        raw = minimal_plan(make_clip(self.path("wide.mp4"), width=1280,
                                     height=720, duration=4.0))
        raw["scenes"][1]["fit"] = "whole"
        plan_path = Path(self.path("plan.json"))
        plan_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        plan = EditPlan.load(str(plan_path))
        built = build_props(self, plan)
        scene = next(item for item in built.props["scenes"]
                     if item["type"] == "capture")
        preset_window = presets.load("studio")["motion"]["window"]
        self.assertLess(scene["window"]["h"], preset_window["h"])
        # The picture reaches the top and bottom of the card it was given,
        # instead of floating in the half-empty window the old engine drew.
        self.assertLessEqual(abs(scene["media"]["offsetY"]), 2)

    def test_cover_losses_report_what_filling_the_window_costs(self):
        wide = camera.cover_losses(974, 1218, {"x": 0, "y": 0, "w": 1280, "h": 720})
        self.assertGreater(wide[0], stage.MAX_COVER_WIDTH_LOSS)
        self.assertAlmostEqual(wide[1], 0.0, places=6)
        square = camera.cover_losses(974, 1218, {"x": 0, "y": 0, "w": 1000, "h": 1200})
        self.assertLess(square[0], stage.MAX_COVER_WIDTH_LOSS)


# --------------------------------------------------------------------------
# Engine selection
# --------------------------------------------------------------------------

class EngineSelectionTests(unittest.TestCase):
    def setUp(self):
        self._available = node.available

    def tearDown(self):
        node.available = self._available
        cli.node.available = self._available

    def _pretend(self, value: bool):
        node.available = lambda *args, **kwargs: value
        cli.node.available = node.available

    def test_explicit_choices_are_honoured_whatever_the_machine_has(self):
        self._pretend(False)
        self.assertEqual(cli.resolve_engine("motion"), "motion")
        self._pretend(True)
        self.assertEqual(cli.resolve_engine("ffmpeg"), "ffmpeg")

    def test_auto_prefers_motion_when_node_is_present(self):
        self._pretend(True)
        self.assertEqual(cli.resolve_engine("auto"), "motion")

    def test_auto_falls_back_to_ffmpeg_without_node(self):
        self._pretend(False)
        self.assertEqual(cli.resolve_engine("auto"), "ffmpeg")

    def test_the_render_parser_offers_both_engines(self):
        parser = cli.build_parser()
        args = parser.parse_args(["render", "plan.json", "--engine", "ffmpeg"])
        self.assertEqual(args.engine, "ffmpeg")
        args = parser.parse_args(["render", "plan.json"])
        self.assertEqual(args.engine, "auto")


# --------------------------------------------------------------------------
# Node discovery, simulated for Windows
# --------------------------------------------------------------------------

class WindowsNodeDiscoveryTests(EnvironmentCase):
    """UNVERIFIED on a real Windows machine: simulation only (see BRIEF.md)."""

    def test_npx_is_a_cmd_shim_on_windows(self):
        self.assertEqual(plat.script_names("npx", plat.WINDOWS)[0], "npx.cmd")
        self.assertIn("npx.exe", plat.script_names("npx", plat.WINDOWS))
        self.assertEqual(plat.script_names("npx", plat.MACOS), ["npx"])
        self.assertEqual(plat.script_names("npx", plat.LINUX), ["npx"])

    def test_a_plain_binary_is_not_given_a_cmd_name(self):
        self.assertNotIn("ffmpeg.cmd", plat.executable_names("ffmpeg", plat.WINDOWS))

    def test_windows_candidates_cover_the_usual_node_installs(self):
        self.set_env(ProgramFiles=r"C:\Program Files",
                     LOCALAPPDATA=r"C:\Users\Élodie\AppData\Local",
                     APPDATA=r"C:\Users\Élodie\AppData\Roaming",
                     USERPROFILE=r"C:\Users\Élodie")
        candidates = plat.candidate_paths("npx", plat.WINDOWS)
        self.assertTrue(candidates)
        self.assertTrue(all("\\" in candidate for candidate in candidates))
        self.assertTrue(any(candidate.endswith(r"nodejs\npx.cmd")
                            for candidate in candidates))
        self.assertTrue(any(r"AppData\Roaming\npm" in candidate
                            for candidate in candidates))
        # Accented user names survive the lookup table untouched.
        self.assertTrue(any("Élodie" in candidate for candidate in candidates))

    def test_an_undefined_variable_drops_its_directory_rather_than_guessing(self):
        self.set_env(ProgramFiles=None, LOCALAPPDATA=None, APPDATA=None,
                     USERPROFILE=None)
        for candidate in plat.candidate_paths("npx", plat.WINDOWS):
            self.assertNotIn("%", candidate)

    def test_posix_candidates_use_posix_separators(self):
        for candidate in plat.candidate_paths("node", plat.MACOS):
            self.assertNotIn("\\", candidate)
            self.assertTrue(candidate.endswith("node"))

    def test_an_explicit_override_never_falls_back(self):
        self.set_env(DEMOCUT_NPX=self.path("does-not-exist.cmd"))
        self.assertIsNone(node.find_npx())


class RemotionCommandTests(EnvironmentCase):
    def test_no_licence_key_is_passed_when_none_is_configured(self):
        self.set_env(**{node.LICENSE_KEY_ENV: None})
        fake = self.path("npx")
        Path(fake).write_text("", encoding="utf-8")
        os.chmod(fake, 0o755)
        self.set_env(DEMOCUT_NPX=fake)
        command = node.remotion_command(["render"])
        self.assertEqual(command[:3], [fake, "--no-install", "remotion"])
        self.assertFalse(any(arg.startswith("--license-key") for arg in command))

    def test_a_configured_key_is_passed_through(self):
        fake = self.path("npx")
        Path(fake).write_text("", encoding="utf-8")
        os.chmod(fake, 0o755)
        self.set_env(DEMOCUT_NPX=fake, **{node.LICENSE_KEY_ENV: "abc123"})
        self.assertIn("--license-key=abc123", node.remotion_command(["render"]))

    def test_a_missing_npx_is_reported_not_guessed(self):
        self.set_env(DEMOCUT_NPX=self.path("nope"))
        with self.assertRaises(node.NodeUnavailable):
            node.remotion_command(["render"])

    def test_describe_names_the_missing_piece(self):
        self.set_env(DEMOCUT_NODE=self.path("nope"))
        report = node.describe()
        self.assertFalse(report["available"])
        self.assertIn("Node", report["reason"])

    def test_the_bundled_project_pins_a_remotion_version(self):
        self.assertTrue(node.project_dir().is_dir())
        self.assertRegex(node.remotion_version() or "", r"^\d+\.\d+\.\d+$")


class MotionPresetTests(unittest.TestCase):
    def test_every_preset_carries_a_motion_section(self):
        for name in presets.available():
            preset = presets.load(name)
            self.assertIn("motion", preset, name)
            section = preset["motion"]
            for key in ("transitions", "transition_frames", "window", "caption",
                        "terminal", "safe", "hud", "timeline",
                        "stage_tones", "title_tone", "cta_tone", "energy", "grain"):
                self.assertIn(key, section, "%s.%s" % (name, key))
            self.assertTrue(section["transitions"])
            self.assertGreaterEqual(section["window"]["h"] / 1920.0, 0.65,
                                    "%s: the proof window must be able to fill "
                                    "two thirds of the frame height" % name)

    def test_one_accent_colour_per_preset(self):
        from democut import theme
        accents = {name: presets.load(name)["colours"]["accent"]
                   for name in presets.available()}
        self.assertEqual(set(accents.values()), {theme.PALETTE['volt']})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
