"""Phase 14: the few style knobs, their bounds, and what they may never break."""

from __future__ import annotations

import io
import json
import os
import re
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path, PureWindowsPath
from unittest import mock

from tests.helpers import TempDirCase, make_clip, minimal_plan, requires_ffmpeg
from tests.test_conversion import SHIPPED, shipped

from democut import (cli, ffmpeg, looks, motion, node, oklch, presets, qa, render, rhythm, sfx, stage,
                     style, style_board, theme)
from democut.plan import EditPlan, PlanError

REPO_ROOT = Path(__file__).resolve().parent.parent
SOURCES = REPO_ROOT / "motion" / "src"
BASES = tuple(style.BASE_PRESETS)
HOUSE = {"look": looks.HOUSE}


def run_cli(args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(args)
    return code, out.getvalue(), err.getvalue()


def styled(base_preset="democut", **knobs):
    return style.apply_to_preset(presets.load(base_preset), knobs)[0]


class OklchTests(unittest.TestCase):
    def test_every_colour_survives_the_round_trip(self):
        for red in range(0, 256, 51):
            for green in range(0, 256, 51):
                for blue in range(0, 256, 51):
                    colour = "#%02X%02X%02X" % (red, green, blue)
                    self.assertEqual(oklch.to_hex(oklch.from_hex(colour)), colour)

    def test_known_values(self):
        # Reference values of the CSS Color 4 sample code.
        for colour, expected in (("#FF0000", (0.628, 0.2577, 29.23)),
                                 ("#0000FF", (0.452, 0.3132, 264.05))):
            for found, wanted in zip(oklch.from_hex(colour), expected):
                self.assertAlmostEqual(found, wanted, delta=0.01 * max(1, wanted))
        self.assertAlmostEqual(oklch.from_hex("#FFFFFF")[0], 1.0, places=3)

    def test_a_colour_srgb_does_not_have_only_loses_chroma(self):
        wild = (0.6, 0.4, 150.0)
        lightness, chroma, hue = oklch.from_hex(oklch.to_hex(wild))
        self.assertAlmostEqual(lightness, 0.6, delta=0.01)
        self.assertLess(oklch.hue_distance(hue, 150.0), 2.0)
        self.assertLess(chroma, 0.4)

    def test_hues_wrap_around(self):
        self.assertAlmostEqual(oklch.hue_distance(350, 10), 20)


class AccentTests(unittest.TestCase):
    def test_hostile_accents_are_adjusted_with_notices_and_separate_alerts(self):
        for asked, base in (("#FFFF00", "paper"), ("#000040", "ink"),
                            (theme.PALETTE["tomato"], "ink")):
            preset, notices = style.apply_to_preset(
                presets.load("democut"), {"accent": asked, "base": base})
            chosen = preset["colours"]["accent_text"]
            self.assert_readable(chosen, base)
            self.assertIn(asked + " -> " + chosen, notices[0])
            alert = preset["colours"]["alert"]
            self.assertGreater(oklch.hue_distance(oklch.from_hex(chosen)[2],
                                                oklch.from_hex(alert)[2]), 50)

    def assert_readable(self, colour, base):
        self.assertGreaterEqual(theme.contrast(colour, theme.PALETTE[base]), 7.0)
        self.assertGreaterEqual(theme.contrast(colour, theme.ink_on(colour)), 4.5)
        self.assertGreaterEqual(oklch.from_hex(colour)[1], style.CHROMA_FLOOR[base])

    def test_the_whole_wheel_is_readable_on_both_bases(self):
        for hue in range(0, 360, 10):
            for lightness in (0.2, 0.45, 0.7, 0.95):
                asked = oklch.to_hex((lightness, 0.15, hue))
                # What sRGB made of it: near black or white a hue drifts.
                real = oklch.from_hex(asked)
                if style.is_neutral(asked):
                    continue
                for base in BASES:
                    with self.subTest(hue=hue, lightness=lightness, base=base):
                        found = style.adjust_accent(asked, base)
                        self.assert_readable(found, base)
                        self.assertLess(oklch.hue_distance(oklch.from_hex(found)[2], real[2]), 6)
                        self.assertEqual(style.adjust_accent(found, base), found)

    def test_a_neutral_accent_falls_back_to_volt_and_says_so(self):
        for asked in ("#000000", "#111111", "#808080", "#FFFFFF", "#7A7F8A"):
            self.assertLess(oklch.from_hex(asked)[1], 0.04)
            for base in BASES:
                with self.subTest(asked=asked, base=base):
                    preset, notices = style.apply_to_preset(
                        presets.load("democut"), {"accent": asked, "base": base})
                    self.assertEqual(notices[0], asked + " est trop neutre : accent volt conservé")
                    self.assertEqual(preset, styled(accent="volt", base=base))
                    self.assertEqual(preset["colours"]["accent_fill"], theme.PALETTE["volt"])
        # A muted colour is still a colour.
        self.assertFalse(style.is_neutral("#5F7F9F"))

    def test_fills_stay_vivid_over_the_whole_wheel(self):
        for hue in range(0, 360, 10):
            for lightness in (0.2, 0.45, 0.55, 0.7, 0.95):
                asked = oklch.to_hex((lightness, 0.15, hue))
                real = oklch.from_hex(asked)
                if style.is_neutral(asked):
                    continue
                with self.subTest(hue=hue, lightness=lightness):
                    fill = style.fill_accent(asked)
                    found = oklch.from_hex(fill)
                    self.assertGreaterEqual(theme.contrast(fill, theme.ink_on(fill)), 4.5)
                    self.assertGreaterEqual(found[0], style.FILL_LIGHTNESS[0] - 0.005)
                    self.assertGreaterEqual(found[1], style.FILL_CHROMA_FLOOR)
                    self.assertLess(oklch.hue_distance(found[2], real[2]), 6)
                    self.assertEqual(style.fill_accent(fill), fill)

    def test_paper_keeps_fills_vivid_and_darkens_only_text(self):
        for asked in ("#FFE600", "#3355FF", style.ACCENTS["flash"], style.ACCENTS["volt"]):
            with self.subTest(asked=asked):
                found = stage.theme_of(styled(accent=asked, base="paper"))
                tones = found["tones"]
                for area in (found["accentFill"], found["terminalResult"]["ground"],
                             tones["volt"]["ground"], tones["paper"]["highlight"]["ground"],
                             tones["ink"]["highlight"]["ground"]):
                    self.assertEqual(area, asked)
                self.assert_readable(found["accentText"], "paper")
                self.assertEqual(tones["paper"]["word"], found["accentText"])
                # No ground or block anywhere wears the darkened variant.
                for tone in tones.values():
                    self.assertNotIn(found["accentText"],
                                     (tone["ground"], tone["highlight"]["ground"]))

    def test_the_two_roles_are_equal_on_ink_when_both_rules_pass(self):
        for asked in list(style.ACCENTS.values()) + ["#FFE600"]:
            found = stage.theme_of(styled(accent=asked, base="ink"))
            self.assertEqual((found["accentFill"], found["accentText"]), (asked, asked))
        found = stage.theme_of(styled(accent="#3355FF", base="ink"))
        self.assertEqual(found["accentFill"], "#3355FF")
        self.assert_readable(found["accentText"], "ink")

    def test_every_tone_of_every_accent_keeps_its_contrasts(self):
        asked = list(style.ACCENTS) + [oklch.to_hex((0.6, 0.18, hue)) for hue in range(0, 360, 30)]
        for accent in asked:
            for base in BASES:
                tones = stage.theme_of(styled(accent=accent, base=base))["tones"]
                for name, tone in tones.items():
                    with self.subTest(accent=accent, base=base, tone=name):
                        for pair in (tone, tone["highlight"]):
                            self.assertGreaterEqual(theme.contrast(pair["ground"], pair["ink"]), 4.5)
                        self.assertGreaterEqual(theme.contrast(tone["word"], tone["ground"]), 4.5)
                        self.assertGreaterEqual(theme.contrast(tone["mark"], tone["ground"]), 3.0)

    def test_the_curated_names_are_eight_and_untouched_on_ink(self):
        self.assertEqual(len(style.ACCENTS), 8)
        self.assertEqual(style.ACCENTS["volt"], theme.PALETTE["volt"])
        for name, colour in style.ACCENTS.items():
            self.assertEqual(style.accent_for(name).on_ink, colour)

    def test_before_never_looks_like_after(self):
        for hue in range(0, 360, 10):
            accent = style.accent_for(oklch.to_hex((0.7, 0.16, hue))).on_ink
            gap = oklch.hue_distance(oklch.from_hex(accent)[2],
                                     oklch.from_hex(style.alert_for(accent))[2])
            self.assertGreater(gap, style.ALERT_HUE_GAP, accent)
        self.assertEqual(style.alert_for(theme.PALETTE["volt"]), theme.PALETTE["tomato"])
        self.assertNotEqual(style.alert_for(style.ACCENTS["orange"]), theme.PALETTE["tomato"])

    def test_an_adjustment_is_announced_and_a_good_colour_is_kept(self):
        _, notices = style.apply_to_preset(presets.load("democut"),
                                           {"accent": "#3355FF", "base": "paper"})
        self.assertEqual(len(notices), 1)
        self.assertRegex(notices[0], r"^#3355FF -> #[0-9A-F]{6} pour rester lisible en texte")
        kept, notices = style.apply_to_preset(presets.load("democut"), {"accent": "#FFE600"})
        self.assertEqual((kept["colours"]["accent"], notices), ("#FFE600", []))

    def test_a_marker_on_paper_is_the_accent_itself(self):
        tones = stage.theme_of(styled(accent="#FFE600", base="ink"))["tones"]
        self.assertEqual(tones["paper"]["highlight"]["ground"], "#FFE600")


class ParsingTests(TempDirCase):
    def parse(self, raw):
        """As a style of the house look; test_looks reads the others."""
        problems, notices = [], []
        found = style.parse(dict(HOUSE, **raw), problems, notices)
        self.assertEqual(found.pop("look"), looks.HOUSE)
        return found, problems, notices

    def test_every_value_of_every_knob_is_accepted(self):
        for key, values in style.CHOICES.items():
            for value in values:
                self.assertEqual(self.parse({key: value}), ({key: value}, [], []))

    def test_every_knob_refuses_what_is_out_of_bounds(self):
        for key, value in (("accent", "chartreuse"), ("accent", "#12"), ("accent", 7),
                           ("base", "grey"), ("type", "Comic Sans"), ("energy", "max"),
                           ("captions", "karaoke"), ("stickers", "douze"), ("grain", "lots"),
                           ("grain", True), ("grain", float("nan"))):
            found, problems, _ = self.parse({key: value})
            self.assertEqual(found, {}, (key, value))
            self.assertEqual(len(problems), 1, (key, value))
            self.assertIn("style.%s" % key, problems[0])

    def test_a_number_of_stickers_from_another_look_is_read_as_an_amount(self):
        self.assertEqual([self.parse({"stickers": count})[0]["stickers"] for count in (0, 1, 12)],
                         ["off", "peu", "beaucoup"])

    def test_grain_is_clamped_and_says_so(self):
        for asked, kept in ((-1, 0.0), (0.5, 0.12), (10**400, 0.12), (-10**400, 0.0)):
            found, problems, notices = self.parse({"grain": asked})
            self.assertEqual((found["grain"], problems, len(notices)), (kept, [], 1))
        self.assertEqual(self.parse({"grain": 0.12})[2], [])

    def test_accents_are_read_leniently(self):
        for written, kept in (("UV Violet", "uv"), ("safety-orange", "orange"),
                              ("#fe0", "#FFEE00"), ("3355ff", "#3355FF")):
            self.assertEqual(self.parse({"accent": written})[0]["accent"], kept)

    def test_an_identity_element_is_not_a_knob(self):
        for key in ("crop_marks", "timecode", "perforations", "logo", "safe_zones",
                    "caption_size", "alert", "font"):
            self.assertIn(key, self.parse({key: 1})[1][0])

    def test_a_plan_reports_its_unknown_style_keys(self):
        raw = json.loads((REPO_ROOT / "examples/cli/edit-plan.json").read_text(encoding="utf-8"))
        with self.assertRaises(PlanError) as caught:
            EditPlan(dict(raw, style={"acent": "uv"}), base_dir=self.tmp)
        self.assertIn("style.acent", str(caught.exception))
        plan = EditPlan(dict(raw, style={"accent": "uv"}), base_dir=self.tmp)
        self.assertEqual(plan.to_dict()["style"], {"accent": "uv"})

    def test_the_first_layer_wins_knob_by_knob(self):
        self.assertEqual(
            style.merge({"accent": "uv"}, {"accent": "ice", "base": "paper"},
                        {"accent": "sun", "base": "ink", "energy": "calme"}),
            {"accent": "uv", "base": "paper", "energy": "calme"})


class ProjectFileTests(TempDirCase):
    def write(self, text, folder="Élodie, démo", encoding="utf-8"):
        directory = Path(self.path(folder))
        directory.mkdir(exist_ok=True)
        (directory / style.PROJECT_FILE).write_bytes(text.encode(encoding))
        return directory

    def test_a_file_saved_by_notepad_is_read(self):
        directory = self.write('{\r\n  "accent": "mint"\r\n}\r\n', encoding="utf-8-sig")
        found = style.project_file([self.tmp, directory])
        self.assertEqual(style.load_project(found), {"accent": "mint"})

    def test_mistakes_name_the_file(self):
        for text, expected in (('{"colour": "red"}', "democut.style.json.colour"),
                               ("{", "democut.style.json"), ("[]", "expected an object")):
            with self.assertRaises(style.StyleError) as caught:
                style.load_project(self.write(text) / style.PROJECT_FILE)
            self.assertIn(expected, str(caught.exception))

    def test_a_windows_project_is_looked_up_with_its_own_separators(self):
        seen = []

        class WindowsPath(PureWindowsPath):
            def is_file(self):
                seen.append(str(self))
                return self.drive == "D:"

        with mock.patch.object(style, "Path", WindowsPath):
            found = style.project_file([r"C:\Users\Élodie\Mon projet", r"D:\démo d'été"])
        self.assertEqual(seen, [r"C:\Users\Élodie\Mon projet\democut.style.json",
                                r"D:\démo d'été\democut.style.json"])
        self.assertEqual(str(found), seen[1])

    def test_init_writes_a_file_that_loads_and_is_never_overwritten_silently(self):
        code, _, _ = run_cli(["style", "init", "--accent", "uv", "--out", self.tmp])
        self.assertEqual(code, cli.EXIT_OK)
        path = Path(self.path(style.PROJECT_FILE))
        self.assertEqual(style.load_project(path),
                         dict(style.complete({"look": looks.DEFAULT}), accent="uv"))
        self.assertEqual(run_cli(["style", "init", "--out", self.tmp])[0], cli.EXIT_ERROR)
        self.assertEqual(style.load_project(path)["accent"], "uv")
        self.assertEqual(
            run_cli(["style", "init", "--force", "--out", self.tmp])[0], cli.EXIT_OK)
        self.assertEqual(style.load_project(path), style.complete({}))
        house = ["--look", looks.HOUSE, "--accent", "uv"]
        self.assertEqual(
            run_cli(["style", "init", "--force", "--out", self.tmp] + house)[0], cli.EXIT_OK)
        self.assertEqual(style.load_project(path), dict(HOUSE, **dict(style.DEFAULTS, accent="uv")))

    def test_init_keeps_the_sticker_count_implied_by_energy(self):
        for flags, expected in ((["--energy", "calme"], "peu"),
                                (["--energy", "calme", "--stickers", "off"], "off")):
            code, _, err = run_cli(["style", "init", "--force", "--out", self.tmp,
                                    "--look", looks.HOUSE] + flags)
            self.assertEqual(code, cli.EXIT_OK, err)
            saved = style.load_project(Path(self.tmp) / style.PROJECT_FILE)
            self.assertEqual(saved["stickers"], expected)


class PrecedenceTests(TempDirCase):
    """Command line, then plan, then project file, then the house."""

    def props(self, *flags, plan_style=None, project=None):
        folder = Path(self.path("projet"))
        folder.mkdir(exist_ok=True)
        raw = dict(style_board.SAMPLE)
        if plan_style:
            raw["style"] = plan_style
        (folder / "edit-plan.json").write_text(json.dumps(raw), encoding="utf-8")
        if project:
            (folder / style.PROJECT_FILE).write_text(json.dumps(project), encoding="utf-8")
        code, _, err = run_cli(["motion-props", str(folder / "edit-plan.json"), "--out",
                                str(folder / "out"), "--voice-engine", "none"] + list(flags))
        self.assertEqual(code, cli.EXIT_OK, err)
        return json.loads((folder / "out" / "props.json").read_text(encoding="utf-8")), err

    @requires_ffmpeg
    def test_each_level_overrides_the_next(self):
        found, _ = self.props()
        self.assertEqual(found["theme"]["look"]["slug"], looks.DEFAULT)
        found, _ = self.props("--look", looks.HOUSE)
        self.assertEqual(found["theme"], stage.theme_of(presets.load("democut")))
        project = {"accent": "mint", "captions": "souligne", "grain": 0.02}
        found, _ = self.props(project=project)
        self.assertEqual(found["theme"]["accentFill"], style.ACCENTS["mint"])
        plan = {"accent": "sun", "captions": "couleur"}
        found, _ = self.props(project=project, plan_style=plan)
        self.assertEqual(found["theme"]["accentFill"], style.ACCENTS["sun"])
        found, err = self.props("--accent", "#3355FF", "--base", "paper",
                                project=project, plan_style=plan)
        self.assertEqual(found["theme"]["accentFill"], "#3355FF")
        self.assertEqual(found["theme"]["accentText"], style.adjust_accent("#3355FF", "paper"))
        self.assertEqual(found["caption"]["style"], "couleur")
        self.assertEqual(found["theme"]["grain"], 0.02)
        self.assertIn("style: #3355FF -> ", err)
        # Another look keeps what means the same everywhere, and its own knobs.
        found, _ = self.props("--look", "manga", project=project, plan_style=plan)
        self.assertEqual(found["theme"]["look"]["slug"], "manga")
        self.assertNotEqual(found["theme"]["grain"], 0.02)

    def test_a_bad_flag_stops_before_rendering(self):
        code, _, err = run_cli(["render", str(REPO_ROOT / "examples/cli/edit-plan.json"),
                                "--out", self.path("out"), "--accent", "chartreuse"])
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("chartreuse", err)
        self.assertFalse(os.path.exists(self.path("out")))

    def test_clamping_notices_reach_both_render_engines(self):
        from argparse import Namespace

        raw = dict(style_board.SAMPLE, style={"grain": -1})
        plan = EditPlan(raw, base_dir=self.tmp)
        (Path(self.tmp) / style.PROJECT_FILE).write_text(
            '{"grain": 3}', encoding="utf-8")
        flags = Namespace(look=looks.HOUSE, style_set=[], **dict.fromkeys(style.KNOBS))
        flags.grain = 2
        with redirect_stderr(io.StringIO()) as err:
            cli._apply_style_options(plan, flags, None)
        for get_preset in (render.preset_for, motion._preset_for):
            _, notices = get_preset(plan, None)
            self.assertEqual(len(notices), 3)
            self.assertEqual(notices, [line.removeprefix("style: ")
                                       for line in err.getvalue().splitlines()])

    def test_direct_plan_clamping_is_in_the_render_notices(self):
        plan = EditPlan(dict(style_board.SAMPLE, style=dict(HOUSE, grain=3)), base_dir=self.tmp)
        self.assertEqual(render.preset_for(plan)[1], ["grain 3 -> 0.12 (0-0.12)"])


class PresetTests(unittest.TestCase):
    def test_no_style_changes_nothing(self):
        for name in presets.available():
            preset = presets.load(name)
            self.assertEqual(style.apply_to_preset(preset, {}), (preset, []))

    def test_the_house_values_spelt_out_give_the_house_look(self):
        self.assertEqual(stage.theme_of(styled(**style.DEFAULTS)),
                         stage.theme_of(presets.load("democut")))

    def test_the_loaded_preset_is_never_edited_in_place(self):
        preset = presets.load("democut")
        before = json.dumps(preset, sort_keys=True)
        style.apply_to_preset(preset, {"accent": "uv", "base": "paper", "type": "brut",
                                       "energy": "calme", "captions": "couleur", "grain": 0.1})
        self.assertEqual(json.dumps(preset, sort_keys=True), before)

    def test_no_knob_reaches_a_fixed_part_of_the_identity(self):
        fixed = ("window", "beats")
        house = presets.load("democut")["motion"]
        for energy in style.ENERGIES:
            for captions in style.CAPTIONS:
                found = styled(accent="uv", type="editorial", energy=energy,
                               captions=captions, stickers="off", grain=0.12)["motion"]
                for key in fixed:
                    self.assertEqual(found.get(key), house.get(key))
                for key in ("size", "min_size", "max_chars"):
                    self.assertEqual(found["caption"][key], house["caption"][key])

    def test_only_bundled_faces_are_ever_named(self):
        house = json.loads((SOURCES / "house.json").read_text(encoding="utf-8"))
        for name, pairing in style.TYPES.items():
            found = stage.theme_of(styled(type=name))
            self.assertEqual(found["fonts"], house["fonts"])
            self.assertEqual({key: face["role"] for key, face in found["type"].items()}, pairing)

    def test_the_cut_stays_the_most_common_transition(self):
        for energy in style.ENERGIES.values():
            mix = energy["transitions"]
            self.assertGreaterEqual(2 * mix.count("cut"), len(mix))
            self.assertLessEqual(energy["strength"], 1.0)

    def test_the_effects_follow_the_level(self):
        events = [{"at": 1.0, "kind": "cut", "strength": 1.0}]
        loud, plain = sfx.cue_list(events, 2.0), sfx.cue_list(events)
        self.assertEqual(len(loud), len(plain))
        self.assertNotEqual(loud, plain)


@requires_ffmpeg
class BuiltVideoTests(TempDirCase):
    def build(self, plan, **knobs):
        plan.style = dict(HOUSE, **knobs)
        preset, _ = render.preset_for(plan)
        tag = "%s-%d" % (plan.project, len(os.listdir(self.tmp)))
        work = Path(self.path(tag)) / "work"
        work.mkdir(parents=True)
        return motion.prepare(plan, preset, work, work.parent / "public", "none", None,
                              allow_network=False)

    def test_no_energy_breaks_the_rhythm_gate(self):
        gaps = {}
        for energy in style.ENERGIES:
            for folder in SHIPPED:
                for stickers in ("off", "beaucoup"):
                    with self.subTest(energy=energy, folder=folder, stickers=stickers):
                        plan = shipped(folder)
                        built = self.build(plan, energy=energy, stickers=stickers).built
                        events = built.rhythm["events"]
                        gap, _ = rhythm.longest_gap([event["at"] for event in events],
                                                    plan.total_duration)
                        self.assertLessEqual(gap, rhythm.MAX_GAP)
                        gaps.setdefault(energy, []).append(len(events) / plan.total_duration)
        self.assertLess(sum(gaps["calme"]), sum(gaps["punchy"]))

    def test_captions_never_go_below_the_floor(self):
        floor = presets.load("democut")["motion"]["caption"]["min_size"]
        for captions in style.CAPTIONS:
            pops = self.build(shipped("examples/cli"), captions=captions,
                              type="editorial").built.props["captions"]
            self.assertTrue(pops)
            self.assertGreaterEqual(min(pop["size"] for pop in pops), floor)

    def test_stickers_are_kept_in_order_up_to_the_limit(self):
        def count(level):
            scenes = self.build(shipped("examples/cli"), stickers=level).built.props["scenes"]
            return [sum(one["kind"] in ("sticker", "emoji") for one in scene["overlays"])
                    for scene in scenes if scene["type"] != "cta"]
        off, few, many = count("off"), count("peu"), count("beaucoup")
        self.assertEqual(sum(off), 0)
        self.assertEqual(few, [min(1, number) for number in many])
        self.assertGreater(sum(many), sum(few))

    def test_the_board_shows_every_panel_whatever_the_style(self):
        for index, knobs in enumerate(({}, {"stickers": "off", "energy": "calme"},
                                       {"base": "paper", "type": "editorial"})):
            work = Path(self.path("board%d" % index)) / "work"
            work.mkdir(parents=True)
            props, _ = style_board.board_props(knobs, work, work / "public")
            video = props["video"]
            self.assertIsNone(video["audio"])
            for scene, panel in zip(video["scenes"], props["panels"]):
                self.assertTrue(scene["from"] < panel["frame"]
                                < scene["from"] + scene["durationInFrames"])
            frame = props["panels"][1]["frame"]
            self.assertTrue(any(word["from"] <= frame < word["to"]
                                for pop in video["captions"] for word in pop["words"]))
            self.assertIn("FICTIF", video["hud"]["disclosure"])


class BoardCommandTests(TempDirCase):
    def test_the_board_leaves_only_the_picture_behind(self):
        with mock.patch.object(node, "run_remotion") as called, \
                mock.patch.object(style_board, "board_props", return_value=({}, ["note"])):
            code, out, err = run_cli(["style", "preview", "--accent", "uv",
                                      "--out", self.path("aperçu du style")])
        self.assertEqual(code, cli.EXIT_OK)
        self.assertEqual(called.call_args[0][0][:2], ["still", "StyleBoard"])
        self.assertIn("style: note", err)
        self.assertEqual(os.listdir(self.path("aperçu du style")), [])
        self.assertIn(style_board.BOARD_NAME, out)

    def test_without_node_it_says_why(self):
        with mock.patch.object(style_board, "render", side_effect=node.NodeUnavailable("no node")):
            code, _, err = run_cli(["style", "preview", "--out", self.tmp])
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("no node", err)

    def test_the_summary_tells_the_stickers_an_energy_implies(self):
        self.assertIn("stickers peu", style_board.summary(dict(HOUSE, energy="calme")))
        self.assertIn("stickers off",
                      style_board.summary(dict(HOUSE, energy="calme", stickers="off")))

    def test_the_list_names_every_choice(self):
        code, out, _ = run_cli(["style", "list"])
        self.assertEqual(code, cli.EXIT_OK)
        for name in list(style.ACCENTS) + [v for values in style.CHOICES.values() for v in values]:
            self.assertIn(name, out)
        self.assertNotIn("\x1b", out)
        self.assertIn("paper fill", out)
        self.assertIn("paper text", out)
        for name in style.ACCENTS:
            chosen = style.accent_for(name)
            row = next(line for line in out.splitlines() if line.split()[:1] == [name])
            self.assertEqual(row.split()[1:4], [chosen.on_ink, chosen.fill, chosen.on_paper])


@requires_ffmpeg
class FallbackTests(TempDirCase):
    def test_ffmpeg_honours_accent_base_and_type(self):
        make_clip(self.path("rush.mp4"))
        plan = EditPlan(dict(minimal_plan("rush.mp4"),
                             style={"accent": "#3355FF", "base": "paper", "type": "editorial"}),
                        base_dir=self.tmp)
        preset, notices = render.preset_for(plan)
        # The colour that moved, and the look an old style without one keeps.
        self.assertEqual(len(notices), 2)
        self.assertIn(looks.HOUSE, " ".join(notices))
        self.assertEqual(preset["colours"]["background"],
                         presets.load("light")["colours"]["background"])
        self.assertEqual(preset["type"]["title"], "accent")
        with mock.patch.object(ffmpeg, "ffmpeg", wraps=ffmpeg.ffmpeg) as called:
            result = render.render(plan, self.path("out"), voice_engine="none")
        graphs = " ".join(str(call.args[0]) for call in called.call_args_list)
        self.assertIn("InstrumentSerif", graphs)
        self.assertIn(render.hex_to_ffmpeg(preset["colours"]["accent_text"]), graphs)
        # Only rules and labels here: the vivid fill would not read on paper.
        self.assertNotIn(render.hex_to_ffmpeg(preset["colours"]["accent_fill"]), graphs)
        pixels, _, _ = ffmpeg.read_rgb_frame(self.path("out/final.mp4"), 0,
                                            crop=(100, 400, 16, 16))
        expected = preset["colours"]["background"]
        for channel in range(3):
            average = sum(pixels[channel::3]) / (len(pixels) / 3)
            self.assertAlmostEqual(average, int(expected[1 + channel * 2:3 + channel * 2], 16),
                                   delta=5)
        report = json.loads((Path(self.path("out")) / "render-report.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual(report["style"]["knobs"], plan.style)
        self.assertEqual(report["style"]["notices"], notices)
        self.assertTrue(Path(result.video if hasattr(result, "video")
                             else Path(self.path("out")) / "final.mp4").is_file())


class SourceTests(unittest.TestCase):
    """The components draw what the props say, not what they remember."""

    def test_components_fill_with_the_fill_and_stroke_with_the_text(self):
        used = {}
        for path in SOURCES.rglob("*.tsx"):
            for role in re.findall(r"theme\.(accent\w*)", path.read_text(encoding="utf-8")):
                used.setdefault(path.name, set()).add(role)
        self.assertEqual(used, {"transitions.tsx": {"accentFill"},
                                "VersusScene.tsx": {"accentFill"},
                                "TitleScene.tsx": {"accentFill"},
                                "PosedMedia.tsx": {"accentText"}})

    HEX = re.compile(r"#[0-9A-Fa-f]{3,8}\b|\b(?:rgba?|hsla?|oklch)\(")
    FACE = re.compile(r"Bricolage|Instrument|JetBrains|fontFamily:\s*['\"`]")

    def test_no_colour_or_font_is_written_in_a_component(self):
        files = [path for pattern in ("*.ts", "*.tsx") for path in SOURCES.rglob(pattern)]
        self.assertGreater(len(files), 20)
        for path in files:
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for pattern in (self.HEX, self.FACE):
                    self.assertIsNone(pattern.search(line), "%s:%d: %s" % (path, number, line))

    def test_the_house_file_is_the_house_preset(self):
        self.assertEqual(json.loads((SOURCES / "house.json").read_text(encoding="utf-8")),
                         stage.theme_of(presets.load("democut")))

    def test_the_line_through_the_logo_shows_on_every_ground(self):
        accents = list(style.ACCENTS) + ["#FFFF00", "#000040", "#808080", theme.PALETTE["tomato"]] + [
            oklch.to_hex((lightness, 0.16, hue)) for hue in range(0, 360, 20)
            for lightness in (0.35, 0.7, 0.9)]
        for accent in accents:
            for base in BASES:
                preset, _ = style.apply_to_preset(presets.load("democut"),
                                                  {"accent": accent, "base": base})
                for tone, colours in stage.tones_of(preset["colours"]).items():
                    self.assertGreaterEqual(theme.contrast(colours["cut"], colours["ground"]), 3.0,
                                            "%s on %s (%s)" % (accent, tone, base))

    def test_the_logo_files_show_their_line_too(self):
        for file, ground in (("studio/wordmark-ink.svg", "paper"), ("assets/wordmark.svg", "ink"),
                             ("studio/icon.svg", "ink")):
            drawn = (SOURCES.parents[1] / "democut" / file).read_text(encoding="utf-8")
            lines = set(re.findall(r'stroke="(#[0-9A-F]{6})"', drawn))
            self.assertEqual(len(lines), 1, file)
            self.assertGreaterEqual(theme.contrast(lines.pop(), theme.PALETTE[ground]), 3.0, file)

    def test_the_ground_shows_on_both_sides_of_the_line(self):
        """Volt on a white letter is 1.2:1: the line must only ever meet the ground."""
        root = SOURCES.parents[1] / "democut"
        for file in ("studio/wordmark-ink.svg", "assets/wordmark.svg", "studio/icon.svg"):
            drawn = (root / file).read_text(encoding="utf-8")
            gap = float(re.search(r'stroke="#000" stroke-width="([\d.]+)"', drawn).group(1))
            line = float(re.findall(r'stroke="#[0-9A-F]{6}" stroke-width="([\d.]+)"', drawn)[-1])
            self.assertGreaterEqual(gap, 2 * line, file)
        played = (SOURCES / "components" / "Wordmark.tsx").read_text(encoding="utf-8")
        gap = int(re.search(r"KEYLINE = (\d+)", played).group(1))
        line = int(re.search(r"stroke=\{cut\} strokeWidth=\{(\d+)\} />\s*</svg>", played).group(1))
        self.assertGreaterEqual(gap, 2 * line)

    def test_the_gates_are_the_ones_the_brief_fixed(self):
        self.assertEqual((rhythm.MAX_GAP, qa.MIN_PROOF_HEIGHT_RATIO), (1.8, 0.62))
        for energy in style.ENERGIES.values():
            self.assertTrue(0.7 <= energy["interval"] <= 1.5)


if __name__ == "__main__":
    unittest.main()
