"""The identity system: overlays, rhythm, sounds, captions and commands."""

import json
import re
import unittest
from pathlib import Path

from democut import (assets, camera, captions, motion, overlays, presets, qa, rhythm,
                     sfx, stage, terminal_type, theme, voice)
from democut.plan import EditPlan, PlanError
from tests.helpers import SHIPPED, TempDirCase, example_media, make_image, make_voice_file, minimal_plan, requires_ffmpeg
from tests.test_motion import build_props

REPO = Path(__file__).resolve().parent.parent


def shipped(folder):
    example_media()
    return EditPlan.load(str(REPO / folder / "edit-plan.json"))


class TokenTests(unittest.TestCase):
    def test_every_ground_reads_against_its_ink(self):
        for name in presets.available():
            for tone, pair in stage.theme_of(presets.load(name))["tones"].items():
                self.assertGreaterEqual(theme.contrast(pair["ground"], pair["ink"]), 4.5,
                                        (name, tone))

    def test_wordmark_is_a_self_contained_drawing(self):
        svg = (assets.ASSETS_DIR / "wordmark.svg").read_text(encoding="utf-8")
        self.assertIn("<path", svg)
        for forbidden in ("<text", "<image", "<script", "href="):
            self.assertNotIn(forbidden, svg)

    def test_components_carry_no_colour_of_their_own(self):
        """Every colour comes from the theme: one file to change, not twenty."""
        for path in (REPO / "motion" / "src").rglob("*.tsx"):
            if path.name == "Root.tsx":
                continue  # Remotion Studio's sample props, never a render's.
            source = path.read_text(encoding="utf-8")
            self.assertEqual(re.findall(r"#[0-9A-Fa-f]{6}\b", source), [], path.name)


class OverlayParsingTests(unittest.TestCase):
    def parse(self, **scene):
        problems = []
        return overlays.parse(scene, "scenes[0]", problems), problems

    def test_shorthand_and_house_styles(self):
        found, problems = self.parse(sticker=["AVANT", "APRÈS"], emoji="feu",
                                     counter={"value": 12500, "label": "vues", "source": "log"})
        self.assertEqual(problems, [])
        self.assertEqual([item.kind for item in found],
                         ["sticker", "sticker", "emoji", "counter"])
        self.assertNotEqual(found[0].data["tone"], found[1].data["tone"])
        self.assertEqual(found[3].text(), "12\u202f500 vues")

    def test_a_number_on_screen_needs_a_source(self):
        found, problems = self.parse(counter={"value": 7})
        self.assertEqual(found, [])
        self.assertIn("source", " ".join(problems))

    def test_mistakes_are_named(self):
        for scene, word in (({"sticker": "x" * 21}, "characters"),
                            ({"emoji": "nope"}, "no emoji"),
                            ({"emoji": ["feu", "fusee", "yeux"]}, "allows 2"),
                            ({"sticker": {"text": "A", "slot": "moon"}}, "slot"),
                            ({"sticker": {"text": "A", "colour": "red"}}, "unknown field"),
                            ({"logo": "Not A Slug"}, "slug"),
                            ({"web_image": {"query": "tv", "align": "up"}}, "align")):
            _, problems = self.parse(**scene)
            self.assertIn(word, " ".join(problems), scene)

    def test_a_named_slot_is_obeyed_but_never_covers_text(self):
        area = {"x": 0, "y": 0, "w": 900, "h": 1000}
        focus = {"x": 0, "y": 700, "w": 900, "h": 300}
        rect, _ = overlays.place((300, 150), area, [(focus, 1.0)], "bottom-right")
        self.assertEqual((rect["x"], rect["y"]), (600, 850))
        rect, _ = overlays.place((300, 150), area, [(focus, 20.0)], "bottom-right")
        self.assertEqual(overlays.overlap(rect, focus), 0.0)

    def test_an_unnamed_slot_goes_where_the_proof_is_not(self):
        area = {"x": 0, "y": 0, "w": 900, "h": 1000}
        rect, cost = overlays.place(
            (300, 150), area, [({"x": 0, "y": 0, "w": 900, "h": 600}, 1.0)])
        self.assertEqual(cost, 0.0)
        self.assertGreaterEqual(rect["y"], 600)

    def test_a_stamp_stuck_on_a_mask_stays_in_the_window(self):
        area = {"x": 40, "y": 192, "w": 910, "h": 1248}
        rect = overlays.stuck_on({"x": 900, "y": 180, "w": 80, "h": 40}, (300, 120), area)
        self.assertLessEqual(rect["x"] + rect["w"], 950)
        self.assertGreaterEqual(rect["y"], 192)


@requires_ffmpeg
class PlanWordingTests(TempDirCase):
    def plan(self, **hook):
        raw = minimal_plan(make_image(self.path("still.png")))
        raw["scenes"][0].update(hook)
        return EditPlan(raw, self.tmp)

    def test_one_accent_word_per_title(self):
        self.assertEqual(self.plan(title="Une *promesse*").scenes[0].title, "Une promesse")
        with self.assertRaisesRegex(PlanError, "accent"):
            self.plan(title="*Une* *promesse*")


class RhythmTests(unittest.TestCase):
    def test_fill_brings_every_gap_under_the_target(self):
        times = [0.4, 5.0]
        added = rhythm.fill(times, 9.0)
        gap, _ = rhythm.longest_gap(times + added, 9.0)
        self.assertLessEqual(gap, rhythm.TARGET_GAP + 1e-6)

    def test_nothing_is_added_while_a_mask_is_being_read(self):
        self.assertTrue(all(at >= 0.9 for at in rhythm.fill([], 4.0, earliest=0.9)))

    def test_longest_gap_counts_both_ends(self):
        self.assertEqual(rhythm.longest_gap([1.0, 2.0], 6.0), (4.0, 2.0))
        self.assertEqual(rhythm.longest_gap([], 3.0), (3.0, 0.0))

    def check(self, at, total=6.0):
        report = qa.Report("x")
        events = [{"at": time, "kind": "cut", "scene": "a"} for time in at]
        qa._check_rhythm(report, {"rhythm": rhythm.summary(events, total),
                                  "total_duration": total})
        return report.checks[-1].to_dict()

    def test_the_gate_measures_the_events_itself(self):
        self.assertEqual(self.check([0, 1.2, 2.4, 3.6, 4.8])["status"], qa.PASS)
        verdict = self.check([0, 1.0, 3.0, 4.5])
        self.assertEqual(verdict["status"], qa.FAIL)
        self.assertIn("2.00", verdict["detail"])

    def test_no_report_is_not_a_pass(self):
        summary = rhythm.summary([{"at": 1.0, "kind": "cut"}], 9.0)
        for incomplete in (None, {}, {"rhythm": summary}):
            report = qa.Report("x")
            qa._check_rhythm(report, incomplete)
            self.assertEqual(report.checks[-1].status, qa.REVIEW)


class SoundTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.kit = sfx.render_kit(Path(self.tmp) / "kit")

    def test_kit_is_deterministic_cached_and_never_loud(self):
        self.assertEqual(set(self.kit), {"whoosh", "pop", "click", "tick"})
        again = sfx.render_kit(Path(self.tmp) / "other")
        for name, path in self.kit.items():
            self.assertEqual(path.read_bytes(), again[name].read_bytes(), name)
            peak = max(abs(value) for value in sfx.read_wav(path)) / 32768.0
            self.assertGreater(peak, 0.02)
            self.assertLessEqual(peak, 10 ** (sfx.MAX_PEAK_DB / 20.0) + 0.01)
        stamp = self.kit["pop"].stat().st_mtime_ns
        sfx.render_kit(Path(self.tmp) / "kit")
        self.assertEqual(self.kit["pop"].stat().st_mtime_ns, stamp)

    def test_events_get_their_sound_and_captions_stay_silent(self):
        cues = sfx.cue_list([{"at": 1.0, "kind": "cut"}, {"at": 2.0, "kind": "sticker"},
                             {"at": 2.5, "kind": "caption"}, {"at": 3.0, "kind": "punch"}])
        self.assertEqual([(cue["sound"], cue["at"]) for cue in cues],
                         [("whoosh", 0.92), ("pop", 2.0)])

    def test_the_bed_lands_on_the_event_and_lasts_the_video(self):
        path = sfx.bed([{"at": 1.0, "sound": "click", "gain_db": 0.0}], 2.0, self.kit,
                       Path(self.tmp) / "bed.wav")
        samples = sfx.read_wav(path)
        self.assertEqual(len(samples), 2 * sfx.RATE)
        self.assertEqual(max(abs(value) for value in samples[:sfx.RATE]), 0)
        self.assertGreater(max(abs(value) for value in samples[sfx.RATE:]), 500)
        self.assertIsNone(sfx.bed([], 2.0, self.kit, Path(self.tmp) / "none.wav"))

    @requires_ffmpeg
    def test_the_soundtrack_ducks_under_the_voice(self):
        narration = Path(make_voice_file(self.path("voice.wav"), 2.0))
        work = Path(self.tmp) / "work"
        work.mkdir()
        mixed, report = motion.build_soundtrack(
            narration, [{"at": 0.5, "kind": "sticker"}], 2.0, work)
        self.assertEqual(report["by_sound"], {"pop": 1})
        self.assertAlmostEqual(voice.wav_duration(mixed), 2.0, delta=0.05)
        alone, _ = motion.build_soundtrack(None, [{"at": 0.5, "kind": "sticker"}], 2.0, work)
        self.assertTrue(alone.is_file())


class CommandWrappingTests(unittest.TestCase):
    def test_a_command_breaks_between_arguments(self):
        rows = terminal_type.wrap_command(
            "$ python -m democut render demo/edit-plan.json --out out --voice-engine say", 34)
        self.assertGreater(len(rows), 1)
        self.assertTrue(rows[0].startswith("$ python -m democut"))
        for row in rows:
            self.assertFalse(re.search(r"--?[a-z-]+$", row), row)
            self.assertLessEqual(len(row), 34)
        self.assertIn("--voice-engine say", " ".join(rows))

    def test_a_short_command_stays_on_one_line(self):
        self.assertEqual(terminal_type.wrap_command("$ democut render plan.json", 34),
                         ["$ democut render plan.json"])


class ShippedDemoTests(TempDirCase):
    """What the shipped demos promise, checked without rendering a frame."""

    def test_each_demo_uses_the_identity(self):
        for folder in SHIPPED:
            plan = shipped(folder)
            kinds = {item.kind for scene in plan.scenes for item in scene.overlays}
            with self.subTest(folder=folder):
                # The demo films the real Studio: a photo from the web would be filler there.
                asked = {"sticker", "emoji"} | (set() if folder == "demo" else {"web_image"})
                self.assertTrue(asked <= kinds, kinds)
                images = [item for scene in plan.scenes for item in scene.overlays
                          if item.kind == "web_image"]
                # Pinned: a refetch cannot swap the picture for another one.
                self.assertTrue(all(isinstance(item.data["pick"], str) for item in images))

    @requires_ffmpeg
    def test_captions_have_their_own_band_in_every_scene(self):
        for folder in SHIPPED:
            built = build_props(self, shipped(folder), "democut")
            top = built.props["caption"]["top"]
            with self.subTest(folder=folder):
                self.assertEqual(built.legibility["proof_over_caption_band"], [])
                for scene in built.props["scenes"]:
                    window = scene.get("window")
                    if window:
                        self.assertLessEqual(window["y"] + window["h"], top, scene["id"])
                        self.assertGreaterEqual(window["h"] / 1920.0, 0.65, scene["id"])
                    for item in scene["overlays"]:
                        box = item["box"]
                        self.assertLessEqual(box["y"] + box["h"], top, (scene["id"], item["kind"]))
                self.assertGreaterEqual(built.legibility["min_body_text_px"], 40)

    @requires_ffmpeg
    def test_neighbouring_scenes_never_share_a_ground(self):
        for name in ("democut", "light"):  # The other two keep one dark ground.
            for folder in SHIPPED:
                scenes = build_props(self, shipped(folder), name).props["scenes"]
                for left, right in zip(scenes, scenes[1:]):
                    self.assertNotEqual(left["tone"], right["tone"], (name, folder, right["id"]))

    @requires_ffmpeg
    def test_the_rhythm_holds_without_counting_captions(self):
        for folder in SHIPPED:
            built = build_props(self, shipped(folder), "democut")
            self.assertLessEqual(built.rhythm["longest_gap_without_captions"]["seconds"],
                                 rhythm.MAX_GAP, folder)

    @requires_ffmpeg
    def test_the_end_card_is_readable_and_signed(self):
        for folder in SHIPPED:
            card = build_props(self, shipped(folder), "democut").props["scenes"][-1]
            with self.subTest(folder=folder):
                self.assertTrue(card["wordmark"])
                self.assertGreaterEqual(card["pill"]["size"], 40)
                stickers = [" ".join(item["lines"]).upper() for item in card["overlays"]
                            if item["kind"] == "sticker"]
                self.assertIn("LIEN EN BIO", stickers)
                boxes = [card["title"]["rect"], card["pill"]["rect"], card["wordmark"]]
                boxes += [item["box"] for item in card["overlays"]]
                for index, one in enumerate(boxes):
                    for other in boxes[index + 1:]:
                        shared = overlays.overlap(one, other)
                        self.assertLess(shared, 0.12 * one["w"] * one["h"])


class CaptionToneTests(unittest.TestCase):
    SCENES = [{"id": "a", "from": 0, "durationInFrames": 40, "tone": "paper", "type": "title",
               "opening": True},
              {"id": "b", "from": 30, "durationInFrames": 60, "tone": "ink", "type": "title",
               "opening": False}]

    def test_the_ink_follows_the_picture_behind_the_words(self):
        self.assertEqual(stage.caption_tone(self.SCENES, 5), "paper")
        self.assertEqual(stage.caption_tone(self.SCENES, 60), "ink")

    def test_a_pop_never_ends_on_an_article(self):
        for token in ("le", "de", "une", "sur", "à"):
            self.assertTrue(captions.ends_weakly(token), token)
        self.assertFalse(captions.ends_weakly("vidéo"))


class MaskedHookTests(TempDirCase):
    @requires_ffmpeg
    def test_both_halves_of_the_hook_are_still_when_their_mask_is_read(self):
        built = build_props(self, shipped("examples/app-capture"), "democut")
        hook = built.props["scenes"][0]
        entry = built.geometry[0]
        self.assertTrue(entry["masks"] and entry["also"])
        probe = int(round(entry["also"][0]["projection"]["sampled_at"] * 30))
        self.assertGreaterEqual(probe, hook["cutAt"] + hook["cutFrames"])
        self.assertEqual({(p["scale"], p["x"], p["y"]) for p in hook["poses"]
                          if p["at"] <= probe}.__len__(), 1)
        self.assertFalse([p for p in hook["pulses"] if p["at"] <= probe])
        self.assertFalse([at for at in hook["shakes"] if at <= probe])

    def test_qa_reads_the_part_of_a_mask_the_interface_leaves_visible(self):
        strip = {"x": 40, "y": 192, "w": 910, "h": 48}
        self.assertEqual(qa._uncovered([400, 200, 800, 300], [strip]), [400, 242, 800, 300])
        self.assertEqual(qa._uncovered([400, 400, 800, 460], [strip]), [400, 400, 800, 460])
        left, top, right, bottom = qa._uncovered([400, 200, 800, 230], [strip])
        self.assertTrue(right - left < 2 or bottom - top < 2 or left >= 800 or right <= 400)


class FlushCameraTests(unittest.TestCase):
    def test_creep_is_bounded(self):
        poses = camera.film([camera.Shot(0, 1.0, 0.0, 0.0)], 600, 0, 30,
                            lambda scale, x, y: {"scale": scale, "x": x, "y": y})
        self.assertGreater(poses[60]["scale"], 1.0)
        self.assertLessEqual(poses[-1]["scale"], 1.0 + camera.MAX_CREEP + 1e-3)


if __name__ == "__main__":
    unittest.main()
