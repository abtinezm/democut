"""Phase 13: the cover's margin, the mask chip, long commands, the post kit."""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.helpers import TempDirCase, requires_ffmpeg
from tests.test_conversion import SHIPPED, shipped
from tests.test_motion import build_props

from democut import ffmpeg, motion, post, presets, qa, stage, terminal_type


@requires_ffmpeg
class CoverMarginTests(TempDirCase):
    def test_every_element_of_every_shipped_cover_is_inside_the_margin(self):
        for folder in SHIPPED:
            built = build_props(self, shipped(folder), "democut")
            motion.frame_cover(built)
            elements = stage.cover_elements(built.props["cover"])
            self.assertEqual([item["name"] for item in elements], ["title", "proof"])
            for item in elements:
                rect = item["rect"]
                with self.subTest(folder=folder, element=item["name"]):
                    self.assertGreaterEqual(rect["x"], 90)
                    self.assertGreaterEqual(rect["y"], 90)
                    self.assertLessEqual(rect["x"] + rect["w"], 1080 - 90)
                    self.assertLessEqual(rect["y"] + rect["h"], 1920 - 90)

    def test_the_result_of_a_transcript_is_whole_on_the_cover(self):
        built = build_props(self, shipped("examples/cli"), "democut")
        crop = motion.frame_cover(built)
        ink = next(entry["ink"] for entry in built.geometry if entry["scene"] == "tests")
        self.assertGreaterEqual(crop["y"] + crop["h"], ink["y"] + ink["h"])
        card = built.props["cover"]["card"]
        self.assertAlmostEqual(card["h"] / card["w"], crop["h"] / crop["w"], delta=0.01)

    def test_a_picture_is_not_cropped_through_a_line_of_text(self):
        width, height = 60, 300
        # Lines of "text" 20 rows tall every 50; the last one straddles the edge.
        rows = [[255 if 20 <= y % 50 < 40 and (x + y) % 6 < 3 else 0 for x in range(width)]
                for y in range(height)]
        pixels = bytes(value for row in rows[:280] for value in row)
        kept = motion.whole_lines(pixels, width, 280)
        self.assertTrue(240 < kept < 270, kept)
        busy = bytes(255 * ((x + y) % 2) for y in range(height) for x in range(width))
        self.assertEqual(motion.whole_lines(busy, width, height), height)

    def cover_check(self, box):
        cover = Path(self.tmp) / "cover.png"
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "color=0xC8FF2E:s=1080x1920", "-vf",
                       "drawbox=%s:color=black:t=fill" % box, "-frames:v", "1", str(cover)])
        report = qa.Report(cover)
        qa._check_cover(report, cover, {
            "legibility": {"frame": [1080, 1920]},
            "cover": {"safe_margin": 90, "elements": []}})
        return next(check for check in report.checks if check.name == "cover")

    def test_qa_reads_the_margin_back(self):
        self.assertEqual(self.cover_check("x=90:y=90:w=900:h=1740").status, qa.PASS)
        self.assertEqual(self.cover_check("x=90:y=1700:w=300:h=220").status, qa.FAIL)


class MaskChipTests(TempDirCase):
    def test_no_preset_masks_in_raw_black(self):
        for name in presets.available():
            self.assertNotEqual(presets.load(name)["colours"]["mask"], "#000000", name)

    @requires_ffmpeg
    def test_the_chip_covers_the_private_area_and_is_labelled(self):
        built = build_props(self, shipped("examples/app-capture"), "democut")
        for scene in built.props["scenes"]:
            if scene["type"] != "capture":
                continue
            chip = scene["media"]["masks"][0]
            # A corner of radius r only stays off the area past r(1 - 1/sqrt 2).
            self.assertGreater(chip["outset"], chip["radius"] * 0.293)
            label = chip["label"]
            self.assertEqual(label["text"], "MASQUÉ")
            self.assertGreaterEqual(label["size"], stage.MASK_LABEL_MIN)
            self.assertGreaterEqual(label["y"], chip["y"])
            self.assertLessEqual(label["x"] + label["w"], chip["x"] + chip["w"])
            self.assertLessEqual(label["y"] + label["h"], chip["y"] + chip["h"])
        hook = built.props["scenes"][0]
        self.assertTrue(hook["before"]["media"]["masks"])
        self.assertIsNone(hook["before"]["media"]["masks"][0]["label"], "illegible that small")

    def test_a_hatch_is_opaque_and_text_under_it_is_not(self):
        width, height = 120, 40
        hatch = [[138 if (x + y) % 20 < 5 else 42 for x in range(width)] for y in range(height)]
        clean = bytes(value for row in hatch for value in row)
        self.assertLess(ffmpeg.hatch_stddev(clean, width), 0.01)
        self.assertGreater(ffmpeg.gray_stats(clean)["stddev"], qa.MAX_MASK_STDDEV)
        # The same chip at 85% opacity over upright strokes.
        leak = bytes(int(0.85 * value + (38 if x % 12 < 4 else 0))
                     for row in hatch for x, value in enumerate(row))
        self.assertGreater(ffmpeg.hatch_stddev(leak, width), qa.MAX_MASK_STDDEV)


class ShellContinuationTests(unittest.TestCase):
    COMMAND = "$ python -m unittest tests.test_cache"

    def setUp(self):
        self.config = presets.load("democut")["motion"]["terminal"]

    def fit(self, width):
        return terminal_type.fit_terminal_block([self.COMMAND], width, 900, self.config,
                                                commands=[0])

    def test_a_command_is_shrunk_to_the_floor_before_it_is_broken(self):
        floor = self.config["min_font_size"]
        exact = len(self.COMMAND) * floor * self.config["mono_advance"]
        fitted = self.fit(exact + 1)
        self.assertEqual([row["text"] for row in fitted["rows"]], [self.COMMAND])
        self.assertEqual(fitted["font_size"], floor)

    def test_past_the_floor_it_continues_like_a_shell_command(self):
        fitted = self.fit(854)
        self.assertEqual([row["text"] for row in fitted["rows"]],
                         ["$ python -m unittest \\", "    tests.test_cache"])

    def test_a_row_and_its_backslash_fit_the_columns(self):
        command = "$ python -m democut render edit-plan.json --out exports/demo --draft"
        for columns in range(24, 60):
            rows = terminal_type.wrap_command(command, columns, shell=True)
            self.assertLessEqual(max(map(len, rows)), columns, rows)
            self.assertEqual(" ".join(row.strip(" \\") for row in rows), command)

    def test_a_slash_command_gets_no_backslash(self):
        rows = terminal_type.wrap_command("$ /changelog depuis v1.3.0", 16, shell=True)
        self.assertGreater(len(rows), 1)
        self.assertNotIn("\\", "".join(rows))


class PostKitTests(TempDirCase):
    def test_every_shipped_plan_writes_its_own_captions_and_comment(self):
        for folder in SHIPPED:
            plan = shipped(folder)
            kit = post.draft(plan)
            target = Path(self.tmp) / "post.md"
            post.write(plan, target, [])
            text = target.read_text(encoding="utf-8")
            with self.subTest(folder=folder):
                self.assertEqual(kit["assembled"], [])
                self.assertEqual(len(set(kit["captions"])), 3)
                for number, caption in enumerate(kit["captions"], 1):
                    self.assertIn("%d. %s" % (number, caption), text)
                comment = text.split("## Pinned comment")[1].split("##")[0].strip()
                self.assertEqual(comment, kit["pinned_comment"])
                self.assertTrue(comment)


if __name__ == "__main__":
    unittest.main()
