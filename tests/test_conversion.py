"""Phase 11: what makes a viewer stop -- frame 0, captions, cover, music."""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.helpers import REPO_ROOT, SHIPPED, TempDirCase, example_media, make_voice_file, requires_ffmpeg
from tests.test_motion import build_props

from democut import captions, ffmpeg, motion, presets, qa, render, stage
from democut.plan import EditPlan, _music

OLD_CAPTION_PX = 80


def shipped(folder):
    example_media()
    return EditPlan.load(str(REPO_ROOT / folder / "edit-plan.json"))


class GeometryTests(unittest.TestCase):
    def test_the_proof_window_stands_above_the_gate_without_help(self):
        self.assertEqual(qa.MIN_PROOF_HEIGHT_RATIO, 0.62)
        self.assertEqual(stage.TARGET_WINDOW_HEIGHT_RATIO, qa.MIN_PROOF_HEIGHT_RATIO)
        for name in presets.available():
            preset = presets.load(name)
            window = preset["motion"]["window"]
            self.assertGreaterEqual(window["h"] / float(preset["output"]["height"]),
                                    qa.MIN_PROOF_HEIGHT_RATIO, name)
            self.assertLess(window["y"] + window["h"], preset["motion"]["caption"]["top"])

    def test_captions_grew_by_a_quarter(self):
        for name in presets.available():
            caption = presets.load(name)["motion"]["caption"]
            self.assertEqual(caption["size"], OLD_CAPTION_PX * 1.25, name)


class CommandTests(unittest.TestCase):
    CONFIG = {"mono_advance": 0.6, "line_spacing": 0.55,
              "min_font_size": 40, "max_font_size": 76}

    def fit(self, text, width=928):
        return render.fit_terminal_type([text], width, 1096, self.CONFIG, [0])

    def test_a_command_shrinks_before_it_wraps(self):
        fitted = self.fit("$ python -m democut doctor --json")
        self.assertEqual([row["text"] for row in fitted["rows"]],
                         ["$ python -m democut doctor --json"])
        self.assertLess(fitted["font_size"], 76)

    def test_past_the_floor_it_breaks_between_arguments(self):
        command = "$ python -m democut render edit-plan.json --out exports/demo --draft"
        fitted = self.fit(command)
        rows = [row["text"].strip() for row in fitted["rows"]]
        self.assertGreater(len(rows), 1)
        self.assertEqual(" ".join(rows), command)
        self.assertFalse([row for row in rows if row.endswith((" -m", "--out"))], rows)


@requires_ffmpeg
class FirstFrameTests(TempDirCase):
    def test_every_shipped_demo_opens_on_its_hook(self):
        for folder in SHIPPED:
            built = build_props(self, shipped(folder), "democut")
            with self.subTest(folder=folder):
                self.assertTrue(built.legibility["hook_on_first_frame"])

    def test_a_hook_without_a_headline_is_noticed(self):
        self.assertFalse(stage.hook_on_first_frame({"type": "capture", "headline": None}))
        self.assertFalse(stage.hook_on_first_frame(
            {"type": "capture", "headline": {"at": 6}}))

    def test_the_cover_carries_the_hook_far_larger_than_the_video_does(self):
        for folder in SHIPPED:
            built = build_props(self, shipped(folder), "democut")
            title = built.props["cover"]["title"]
            text = " ".join(run["text"] for line in title["lines"] for run in line)
            with self.subTest(folder=folder):
                self.assertEqual(text.split(),
                                 shipped(folder).scenes[0].headline.replace("*", "").split())
                self.assertGreaterEqual(title["size"], 170)
                # TikTok's grid keeps the middle 3:4 of a 9:16 frame.
                self.assertGreaterEqual(title["rect"]["y"], 240)
                self.assertLessEqual(title["rect"]["y"] + title["rect"]["h"], 1680)

    def test_the_cover_never_shows_the_hook_twice(self):
        built = build_props(self, shipped("examples/cli"), "democut")
        self.assertEqual(motion.cover_scene(built)["id"], "tests")
        self.assertGreater(motion.cover_time(built), 2.0)


class MusicTests(TempDirCase):
    def parse(self, **changes):
        track = Path(self.tmp) / "bed.wav"
        track.write_bytes(b"x")
        raw = {"file": "bed.wav", "licence": "CC0", "source": "https://example.org/bed",
               "title": "Bed"}
        raw.update(changes)
        problems = []
        return _music(raw, problems, Path(self.tmp)), problems

    def test_only_cc0_is_accepted(self):
        music, problems = self.parse()
        self.assertFalse(problems)
        self.assertEqual(music["licence"], "CC0")
        self.assertTrue(self.parse(licence="CC BY 4.0")[1])

    def test_a_source_is_required_for_the_credits(self):
        self.assertTrue(self.parse(source="")[1])

    @requires_ffmpeg
    def test_a_short_track_is_looped_under_the_whole_video(self):
        music, _ = self.parse()
        make_voice_file(music["file"], 1.0)
        work = Path(self.tmp) / "work"
        work.mkdir()
        bed, _ = motion.build_soundtrack(None, [], 3.0, work, music)
        code, _, log = ffmpeg.ffmpeg(["-i", str(bed), "-af", "volumedetect", "-f", "null", "-"])
        self.assertIn("mean_volume", log)
        self.assertNotIn("mean_volume: -91", log)


class FallbackCaptionTests(unittest.TestCase):
    def test_captions_fit_the_frame_at_their_new_size(self):
        for name in presets.available():
            preset = presets.load(name)
            width = preset["output"]["width"] - 2 * preset["caption"]["margin_h"]
            # libass sizes the whole line box; Barlow Bold averages about 0.45 of it.
            self.assertLessEqual(
                captions.MAX_CHARS_PER_LINE * preset["caption"]["size"] * 0.45, width, name)


if __name__ == "__main__":
    unittest.main()
