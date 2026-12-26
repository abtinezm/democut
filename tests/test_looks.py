"""Phase 23: ten looks beside the house's, each declared in one file."""

from __future__ import annotations

import copy
import io
import itertools
import json
import re
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests.helpers import TempDirCase, make_clip, minimal_plan, requires_ffmpeg
from tests.test_conversion import shipped
from tools import make_fonts_doc

from democut import (assets, camera, clearance, cli, looks, motion, operations, platform_support,
                     presets, qa, render, rhythm, sfx, stage, style, style_board, theme)
from democut.plan import EditPlan

REPO = Path(__file__).resolve().parent.parent
KITS = REPO / "motion" / "src" / "looks"
STILLS = REPO / "democut" / "studio" / "looks"
TEN = [slug for slug in looks.available() if slug != looks.HOUSE]
SHARED = {"index.ts", "kit.tsx", "transitions.tsx"}


def choices(look):
    """Every combination of the options a look offers."""
    named = [(name, list(knob["options"])) for name, knob in look["knobs"].items()
             if knob["type"] == "choice"]
    for values in itertools.product(*(options for _, options in named)):
        yield dict(zip((name for name, _ in named), values))


class LookFileTests(unittest.TestCase):
    def test_there_are_ten_and_the_house(self):
        self.assertEqual(len(TEN), 10)
        self.assertEqual((looks.DEFAULT, looks.available()[0]), ("riso-zine", "riso-zine"))
        self.assertIn(looks.HOUSE, looks.available())

    def test_every_look_is_what_the_schema_asks_and_reads_in_every_choice(self):
        for slug in looks.available():
            with self.subTest(look=slug):
                self.assertEqual(looks.check(looks.load(slug)), [])
                self.assertEqual(looks.load(slug)["slug"], slug)

    def test_a_broken_look_is_told_what_is_wrong(self):
        def broken(change):
            look = copy.deepcopy(looks.load("manga"))
            change(look)
            return " ".join(looks.check(look))
        self.assertIn("tone_en", broken(lambda look: look.pop("tone_en")))
        self.assertIn("no bundled face", broken(
            lambda look: look["engine"]["type"].update(title="comic-sans")))
        self.assertIn("not in the palette", broken(
            lambda look: look["engine"]["colours"].update(background="nowhere")))
        self.assertIn("under", broken(
            lambda look: look["palette"].update(caption_ink=look["palette"]["bg"])))
        self.assertIn("under 3.3", broken(      # the line that slices the logo
            lambda look: look["engine"]["tones"]["ink"].update(
                cut=look["engine"]["tones"]["ink"]["ground"])))
        self.assertIn("out of bounds", broken(
            lambda look: look["knobs"]["energy"].update(default=99)))

    def test_every_look_has_its_component_and_its_still(self):
        self.assertEqual({path.stem for path in KITS.iterdir() if path.name not in SHARED},
                         set(TEN))
        index = (KITS / "index.ts").read_text(encoding="utf-8")
        for slug in TEN:
            self.assertIn("from './%s'" % slug, index)
        self.assertEqual({path.stem for path in STILLS.glob("*.jpg")}, set(looks.available()))

    def test_components_only_name_colours_their_palette_has(self):
        for slug in TEN:
            source = (KITS / (slug + ".tsx")).read_text(encoding="utf-8")
            named = set(re.findall(r"\bc\.([a-z][a-z0-9_]*)", source))
            self.assertTrue(named, slug)
            self.assertEqual(named - set(looks.load(slug)["palette"]), set(), slug)

    def test_every_look_has_a_sound_of_the_set(self):
        for slug in TEN:
            self.assertIn(looks.load(slug)["engine"]["sfx"], sfx.MOODS, slug)


class FontTests(unittest.TestCase):
    def test_every_face_is_a_whole_file_with_a_free_licence_beside_it(self):
        for key, entry in assets.LOOK_FONTS.items():
            with self.subTest(font=key):
                data = (assets.FONTS_DIR / entry["file"]).read_bytes()
                count = struct.unpack(">H", data[4:6])[0]
                for at in range(count):
                    _, _, start, length = struct.unpack(">4sIII", data[12 + 16 * at:28 + 16 * at])
                    self.assertLessEqual(start + length, len(data))
                self.assertIn(entry["licence"], ("OFL-1.1", "Apache-2.0"))
                licence = assets.ASSETS_DIR / "font-licenses" / entry["licence_file"]
                self.assertTrue(licence.is_file())

    def test_nothing_is_bundled_for_nothing(self):
        worn = {face for slug in TEN for face in looks.load(slug)["engine"]["type"].values()}
        self.assertEqual(set(assets.LOOK_FONTS) - worn, set())

    def test_the_page_about_fonts_is_up_to_date(self):
        page = make_fonts_doc.PAGE.read_text(encoding="utf-8")
        self.assertEqual(page, make_fonts_doc.page(), "run tools/make_fonts_doc.py")
        for path in assets.FONTS_DIR.glob("*.ttf"):
            self.assertIn("`%s`" % path.name, page)

    def test_nothing_is_fetched_when_a_look_is_drawn(self):
        for path in (REPO / "motion" / "src").rglob("*.ts*"):
            self.assertNotRegex(path.read_text(encoding="utf-8"),
                                r"fonts\.(googleapis|gstatic)|@remotion/google-fonts", path.name)


class KnobTests(unittest.TestCase):
    def test_a_number_out_of_bounds_is_brought_back_and_said(self):
        for slug in TEN:
            for name, knob in looks.load(slug)["knobs"].items():
                if knob["type"] != "range":
                    continue
                for asked, kept in ((knob["max"] + 100, knob["max"]), (-100, knob["min"])):
                    with self.subTest(look=slug, knob=name, asked=asked):
                        problems, notices = [], []
                        read = style.parse({"look": slug, name: asked}, problems, notices)
                        self.assertEqual((problems, read[name]), ([], kept))
                        self.assertEqual(len(notices), 1)
                        self.assertIn(name, notices[0])

    def test_an_unknown_option_or_knob_is_named(self):
        for slug in TEN:
            for name, knob in looks.load(slug)["knobs"].items():
                problems = []
                style.parse({"look": slug, name: "nimporte"}, problems)
                self.assertEqual(len(problems), 1, (slug, name))
                self.assertIn(name, problems[0])
            problems = []
            style.parse({"look": slug, "sparkles": 3}, problems)
            self.assertIn("sparkles", " ".join(problems))
        problems = []
        style.parse({"look": "vaporwave"}, problems)
        self.assertIn("riso-zine", " ".join(problems))

    def test_another_look_starts_from_its_own_knobs(self):
        kept = style.merge({"look": "neon-arcade", "glow": 1, "scanlines": 0}, {"look": "manga"})
        self.assertEqual(kept, {"look": "neon-arcade", "glow": 1, "scanlines": 0})
        self.assertEqual(style.merge({"look": "manga"}, kept), {"look": "manga"})

    def test_any_colour_tints_any_look_and_still_reads(self):
        for slug in TEN:
            for accent in ("#C8FF2E", "#0033FF", "#7A0000", "#FFFFFF", "#101010"):
                worn, _ = style.wear(slug, {"accent": accent})
                self.assertEqual(looks.too_close(looks.load(slug), worn.palette), [],
                                 (slug, accent))


class ResolvingTests(unittest.TestCase):
    def test_who_chooses_the_look(self):
        for given, preset, wanted in (
                ({}, "democut", "riso-zine"), ({}, "light", looks.HOUSE),
                ({"accent": "#3355FF"}, "democut", "riso-zine"),
                ({"base": "paper"}, "democut", looks.HOUSE),
                ({"type": "brut", "look": "manga"}, "light", "manga")):
            self.assertEqual(style.resolve(given, preset)[0], wanted, (given, preset))

    def test_the_preset_decides_what_a_page_shows_of_a_style_left_alone(self):
        self.assertEqual(style.complete({}, "light")["base"], "paper")
        self.assertEqual(style.complete({}, "studio")["base"], "ink")
        self.assertEqual(style.shades({}, "light")["ground"],
                         presets.load("light")["colours"]["background"])

    def test_a_look_that_is_worn_is_reported_with_its_colours(self):
        for slug in looks.available():
            shades = style.shades({"look": slug})
            self.assertEqual(set(shades), {"ground", "accent"})
            for colour in shades.values():
                self.assertRegex(colour, r"^#[0-9A-F]{6}$")


class BlendTests(unittest.TestCase):
    def test_the_manga_ink_blends_from_the_element_that_scales(self):
        # Blended from inside a scaled parent, the yellow multiplied with nothing
        # and covered the capture for a second and a half.
        focus = re.search(r"  Focus: .*?\n  \},\n", (KITS / "manga.tsx").read_text(encoding="utf-8"), re.S).group(0)
        blended = [line for line in focus.splitlines() if "mixBlendMode" in line]
        self.assertEqual(len(blended), 1)
        self.assertIn("...box", blended[0])
        self.assertIn("scale:", next(line for line in focus.splitlines() if "const box" in line))
        self.assertNotIn("<div style={box}>", focus)


class GateTests(TempDirCase):
    """What no look may break, measured on a real plan without drawing it."""

    def build(self, example="examples/cli", project="", **knobs):
        plan = shipped(example)
        plan.project = project or plan.project
        plan.style = knobs
        preset, notices = render.preset_for(plan)
        work = Path(tempfile.mkdtemp(dir=self.tmp)) / "work"
        work.mkdir()
        return preset, notices, plan, motion.prepare(
            plan, preset, work, work.parent / "public", "none", None, allow_network=False).built

    def judge(self, preset, plan, built):
        measured = built.legibility
        self.assertGreaterEqual(measured["min_body_text_px"], qa.MIN_BODY_TEXT_PX)
        self.assertGreaterEqual(measured["min_fine_print_px"], qa.MIN_FINE_PRINT_PX)
        self.assertEqual(measured["proof_over_caption_band"], [])
        self.assertTrue(measured["proof_scenes"])
        self.assertGreaterEqual(measured["proof_height_ratio"], 0.65)
        self.assertGreaterEqual(min(scene["height_ratio"] for scene in measured["proof_scenes"]),
                                qa.MIN_PROOF_HEIGHT_RATIO)
        gap, start = rhythm.longest_gap([event["at"] for event in built.rhythm["events"]],
                                        plan.total_duration)
        self.assertLessEqual(gap, rhythm.MAX_GAP, "from %.2f s" % start)
        self.assertEqual(clearance.crowded(built.layout), [])

    def test_every_look_reads_and_keeps_its_pace(self):
        for slug in looks.available():
            with self.subTest(look=slug):
                preset, notices, plan, built = self.build(look=slug)
                self.assertEqual(notices, [])
                self.judge(preset, plan, built)
                self.assertEqual((built.props["theme"].get("look") or {}).get("slug", looks.HOUSE),
                                 slug)

    def test_the_slowest_and_barest_setting_of_every_look_too(self):
        for slug in TEN:
            with self.subTest(look=slug):
                least = {name: knob["min"] for name, knob in looks.load(slug)["knobs"].items()
                         if knob["type"] == "range"}
                preset, _, plan, built = self.build(look=slug, **least)
                self.judge(preset, plan, built)

    def test_no_title_touches_a_card_or_a_sticker_in_any_variant(self):
        for slug in looks.available():
            spread = looks.load(slug)["knobs"]
            most = {name: knob["max"] for name, knob in spread.items() if knob["type"] == "range"}
            for example in ("examples/cli", "examples/app-capture"):
                for values in (looks.load(slug)["variant"]["set"], most):
                    with self.subTest(look=slug, example=example, values=values):
                        built = self.build(example, look=slug, **values)[-1]
                        self.assertEqual(clearance.crowded(built.layout), [])
                        self.assertGreaterEqual(clearance.narrowest(built.layout),
                                                clearance.MIN_GAP)

    def test_the_words_on_a_photo_read_on_their_plate(self):
        for slug in looks.available():
            choices = [{name: option} for name, knob in looks.load(slug)["knobs"].items()
                       if knob["type"] == "choice" for option in knob["options"]]
            for values in [{}] + choices:
                tones = self.build(look=slug, **values)[-1].props["theme"]["tones"]
                for tone in ("volt", "tomato"):         # what `Overlays` prints a photo in
                    with self.subTest(look=slug, values=values, tone=tone):
                        best = max(theme.contrast(tones[tone][part], tones["ink"]["ground"])
                                   for part in ("ink", "ground"))
                        self.assertGreaterEqual(best, 3.0)

    def test_the_line_through_the_logo_only_marks_our_own_name(self):
        for slug in TEN:    # the house draws its own wordmark: `style.cut_line`
            for values in ({}, looks.load(slug)["variant"]["set"]):
                with self.subTest(look=slug, values=values):
                    built = self.build(look=slug, **values)[-1]
                    outro = built.props["scenes"][-1]["outro"]
                    self.assertFalse([run for line in outro["lines"] for run in line if "cut" in run])
                    built = self.build(project="DemoCut", look=slug, **values)[-1]
                    outro = built.props["scenes"][-1]["outro"]
                    self.assertEqual([len(outro["lines"]), outro["lines"][1][0]["text"].lower()],
                                     [2, "cut"])
                    line = outro["lines"][1][0]["cut"]
                    self.assertGreater(line["at"], outro["at"])
                    self.assertTrue(0 < line["x"] < outro["size"] and line["h"] > 0)

    @requires_ffmpeg
    def test_a_wide_recording_fills_its_opening_card(self):
        clip = make_clip(self.path("wide.mp4"), width=1440, height=900)
        raw = minimal_plan(clip)
        raw["scenes"][0] = {"id": "hook", "type": "capture", "source": clip, "in": 0, "out": 2,
                            "headline": "Un écran *large*", "voice": "Voici.",
                            "evidence": "wide.mp4 0-2", "fit": "whole"}
        for slug in TEN:
            with self.subTest(look=slug):
                plan = EditPlan(dict(raw, style={"look": slug}), base_dir=self.tmp)
                preset, _ = render.preset_for(plan)
                work = Path(self.path(slug + "-wide")) / "work"
                work.mkdir(parents=True)
                scene = motion.prepare(plan, preset, work, work.parent / "public", "none", None,
                                       allow_network=False).built.props["scenes"][0]
                window, card, title = scene["window"], scene["card"], scene["headline"]["rect"]
                self.assertAlmostEqual(window["w"] / window["h"], 1.6, delta=0.02)
                self.assertEqual([card[key] for key in "xywh"], [window[key] for key in "xywh"])
                self.assertGreaterEqual(card["y"], title["y"] + title["h"])

    @requires_ffmpeg
    def test_a_focus_at_the_top_of_a_tall_recording_is_under_the_opening_title(self):
        clip = make_clip(self.path("tall.mp4"), width=820, height=1024)
        raw = minimal_plan(clip)
        raw["scenes"][0] = {"id": "hook", "type": "capture", "source": clip, "in": 0, "out": 2,
                            "headline": "Une *tête*", "voice": "Voici.",
                            "evidence": "tall.mp4 0-2",
                            "focus": {"x": 210, "y": 20, "w": 400, "h": 420}}
        for slug in TEN:
            with self.subTest(look=slug):
                plan = EditPlan(dict(raw, style={"look": slug}), base_dir=self.tmp)
                preset, _ = render.preset_for(plan)
                work = Path(self.path(slug + "-tall")) / "work"
                work.mkdir(parents=True)
                scene = motion.prepare(plan, preset, work, work.parent / "public", "none", None,
                                       allow_network=False).built.props["scenes"][0]
                window, media = scene["window"], scene["media"]
                focus = dict(media["highlight"], y=media["highlight"]["y"] + media["offsetY"])
                seen = camera.on_screen(focus, scene["poses"][-1], window["w"], window["h"],
                                        (window["x"], window["y"]))
                self.assertGreaterEqual(seen["y"], scene["card"]["y"])

    def test_a_long_word_stays_inside_the_margins_of_the_cover(self):
        for slug in TEN:
            with self.subTest(look=slug):
                plan = shipped("examples/cli")
                plan.style = {"look": slug}
                preset, _ = render.preset_for(plan)
                builder = stage.Builder(plan, preset, None, Path(self.tmp))
                scene = plan.scenes[0]
                scene.title, scene.accent = "Personnages 3D gratuits", {"title": "gratuits"}
                title = stage.cover_elements(builder.cover(scene, "ink"))[0]["rect"]
                self.assertLessEqual(title["x"] + title["w"], 1080 - stage.COVER_MARGIN)

    def test_every_caption_fits_its_column_at_seventy_two_pixels_or_more(self):
        for slug in TEN:
            with self.subTest(look=slug):
                preset, _, _, built = self.build(look=slug)
                setting = stage.TypeSetting(preset)
                room = 1080 - preset["motion"]["safe"]["right"]
                for pop in built.props["captions"]:
                    self.assertGreaterEqual(pop["size"], 72)
                    self.assertLessEqual(setting.caption_width(
                        [word["text"] for word in pop["words"]], pop["size"]), room, pop)


class ClearanceTests(unittest.TestCase):
    """The rule itself: what is measured, and what a crowded picture is called."""

    @staticmethod
    def layout(**shapes):
        def shape(name, rect):
            return {"what": name, "text": name, "from": 0, "until": 60,
                    "corners": clearance.quad(dict(zip("xywh", rect)))}
        return {"min_gap": clearance.MIN_GAP, "row_gap": clearance.ROW_GAP, "scenes": [
            {"scene": "hook", "shapes": [shape(*item) for item in shapes.items()]}]}

    def test_a_gap_is_measured_between_corners_that_lean(self):
        flat = clearance.quad({"x": 0, "y": 0, "w": 100, "h": 100})
        self.assertEqual(clearance.gap(flat, clearance.quad({"x": 130, "y": 0, "w": 9, "h": 9})), 30)
        self.assertAlmostEqual(clearance.gap(
            flat, clearance.quad({"x": 130, "y": 140, "w": 9, "h": 9})), 50)
        self.assertEqual(clearance.gap(flat, clearance.quad({"x": 99, "y": 40, "w": 9, "h": 9})), 0)
        # The same square on its corner reaches 21 pixels further to the left.
        leaning = clearance.quad({"x": 130, "y": 0, "w": 100, "h": 100}, turn=45)
        self.assertAlmostEqual(clearance.gap(flat, leaning), 9.3, delta=0.2)

    def test_a_title_that_touches_its_card_fails_qa(self):
        for card, status in ((210, qa.FAIL), (240, qa.PASS)):
            report = qa.Report("final.mp4")
            qa._check_layout(report, {"layout": self.layout(
                title=(90, 100, 700, 100), card=(90, card, 900, 600))})
            self.assertEqual([check.status for check in report.checks], [status])
        report = qa.Report("final.mp4")
        qa._check_layout(report, {"engine": "ffmpeg"})
        self.assertEqual(report.checks[0].status, qa.REVIEW)

    def test_a_sticker_on_a_line_of_proof_is_crowded_unless_the_plan_put_it_there(self):
        layout = self.layout(row=(100, 500, 400, 50), sticker=(480, 480, 120, 120))
        self.assertEqual(clearance.crowded(layout)[0]["pair"], ["row", "sticker"])
        layout["scenes"][0]["shapes"][1]["placed"] = True
        self.assertEqual(clearance.crowded(layout), [])

    def test_what_is_not_on_screen_together_does_not_collide(self):
        layout = self.layout(title=(90, 100, 700, 100), sticker=(90, 150, 100, 100))
        layout["scenes"][0]["shapes"][1]["from"] = 60
        self.assertEqual(clearance.crowded(layout), [])


class FallbackTests(TempDirCase):
    """The FFmpeg engine draws the same look without its movement (see test_flatstage)."""

    def test_every_look_says_how_it_is_drawn_flat(self):
        for slug in TEN:
            plan = EditPlan(dict(style_board.SAMPLE, style={"look": slug}), base_dir=self.tmp)
            preset, _ = render.preset_for(plan)
            for colour in preset["colours"].values():
                self.assertRegex(colour, r"^#[0-9A-Fa-f]{6}$", slug)


class DoorTests(TempDirCase):
    """The command line and the catalogue the MCP server and the Studio read."""

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_the_list_shows_every_look_and_knob(self):
        code, out, _ = self.run_cli("style", "list")
        self.assertEqual(code, 0)
        for slug in TEN:
            self.assertIn("\n" + slug, "\n" + out)
            for name in looks.load(slug)["knobs"]:
                self.assertIn(name, out)

    def test_a_flag_and_its_set_spelling_say_the_same(self):
        for flags in (["--energy", "0.7"], ["--set", "energy=0.7"]):
            code, _, err = self.run_cli("style", "init", "--force", "--out", self.tmp,
                                        "--look", "riso-zine", "--accent", "334455", *flags)
            self.assertEqual(code, 0, err)
            saved = style.load_project(Path(self.tmp) / style.PROJECT_FILE)
            self.assertEqual((saved["energy"], saved["accent"]), (0.7, "#334455"))

    def test_a_look_that_does_not_exist_stops_before_rendering(self):
        code, _, err = self.run_cli("render", str(REPO / "examples/cli/edit-plan.json"), "--out",
                                    self.path("out"), "--look", "vaporwave")
        self.assertNotEqual(code, 0)
        self.assertIn("vaporwave", err)
        self.assertFalse(Path(self.path("out")).exists())

    def test_the_catalogue_tells_both_languages_and_the_colours(self):
        cards = {card["slug"]: card for card in operations.catalogue()["looks"]}
        self.assertEqual(list(cards), looks.available())
        for slug in TEN:
            self.assertTrue(cards[slug]["tone"] and cards[slug]["tone_en"])
            for knob in cards[slug]["knobs"]:
                self.assertTrue(knob["label"] and knob["label_en"])
                for option in knob.get("options", []):
                    self.assertTrue(option["label"] and option["label_en"])

    def test_the_examples_wear_the_default(self):
        for path in (REPO / "examples").glob("*/edit-plan*.json"):
            plan = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(style.resolve(plan.get("style") or {}, plan["preset"])[0],
                             looks.DEFAULT, path)


class WorkFolderTests(TempDirCase):
    def test_a_folder_is_emptied_and_used_again(self):
        folder = Path(self.path(".work"))
        (folder / "old").mkdir(parents=True)
        self.assertEqual(platform_support.fresh_folder(folder), folder)
        self.assertEqual(list(folder.iterdir()), [])

    def test_a_folder_the_system_holds_on_to_does_not_stop_a_render(self):
        """iCloud and OneDrive leave copies that cannot be removed for a while."""
        folder = Path(self.path(".work"))
        folder.mkdir()
        (folder / "held").write_text("x", encoding="utf-8")
        with mock.patch.object(platform_support.shutil, "rmtree"):
            found = platform_support.fresh_folder(folder)
        self.assertEqual(found.name, ".work-2")
        self.assertEqual(list(found.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
