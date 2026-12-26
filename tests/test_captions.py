"""Subtitles: wrapping, timing on the measured audio, SRT/ASS writing."""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.helpers import TempDirCase, make_clip, minimal_plan, requires_ffmpeg

from democut import captions, presets
from democut.plan import EditPlan, resolve_timeline


class WrapTests(unittest.TestCase):
    def test_short_text_is_one_line(self):
        self.assertEqual(captions.wrap("Bonjour"), ["Bonjour"])

    def test_never_exceeds_two_lines(self):
        lines = captions.wrap("un deux trois quatre cinq six sept huit neuf dix onze")
        self.assertLessEqual(len(lines), captions.MAX_LINES)

    def test_lines_are_balanced(self):
        lines = captions.wrap("La planche de frames horodatée sert à choisir")
        self.assertEqual(len(lines), 2)
        self.assertLess(abs(len(lines[0]) - len(lines[1])), 14)

    def test_accents_are_preserved(self):
        lines = captions.wrap("à l'écran : ça marche, démo réelle")
        self.assertIn("à", " ".join(lines))

    def test_no_word_is_lost(self):
        text = "une commande vérifie la machine encodage sous-titres voix"
        self.assertEqual(" ".join(captions.wrap(text)).split(), text.split())


class SplitTests(unittest.TestCase):
    def test_short_block_is_a_single_cue(self):
        self.assertEqual(len(captions.split_text("Phrase courte.")), 1)

    def test_long_block_is_split(self):
        text = ("Une commande vérifie la machine : encodage, sous-titres, voix, "
                "puis elle rend la vidéo verticale et la QA tranche.")
        chunks = captions.split_text(text)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk),
                                 captions.MAX_CHARS_PER_LINE * captions.MAX_LINES)

    def test_splitting_loses_nothing(self):
        text = ("Elle inspecte le rush, puis sort la vidéo. "
                "Le chemin privé est masqué par une zone opaque.")
        self.assertEqual(" ".join(captions.split_text(text)).split(), text.split())


class SrtTests(TempDirCase):
    def test_round_trip(self):
        cues = [
            captions.Cue(0.0, 1.5, ["Première ligne", "deuxième ligne"]),
            captions.Cue(1.5, 3.2, ["Ça marche"]),
        ]
        path = Path(self.path("captions.srt"))
        captions.write_srt(cues, path)
        self.assertEqual(path.read_bytes().decode("utf-8")[:1], "1")
        parsed = captions.parse_srt(path)
        self.assertEqual(len(parsed), 2)
        self.assertAlmostEqual(parsed[0].end, 1.5, places=3)
        self.assertEqual(parsed[0].lines, ["Première ligne", "deuxième ligne"])
        self.assertEqual(parsed[1].lines, ["Ça marche"])

    def test_file_is_utf8_with_lf_endings(self):
        path = Path(self.path("c.srt"))
        captions.write_srt([captions.Cue(0, 1, ["à l'écran"])], path)
        raw = path.read_bytes()
        self.assertNotIn(b"\r\n", raw)
        raw.decode("utf-8")  # must not raise

    def test_parse_rejects_a_broken_file(self):
        path = Path(self.path("broken.srt"))
        path.write_text("1\nnot a timing line\ntexte\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            captions.parse_srt(path)

    def test_millisecond_rounding_does_not_produce_1000(self):
        path = Path(self.path("round.srt"))
        captions.write_srt([captions.Cue(0.9999, 2.0, ["x"])], path)
        self.assertNotIn(",1000", path.read_text(encoding="utf-8"))


class AssTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.style = dict(presets.load("studio")["caption"])

    def test_script_resolution_matches_the_video(self):
        path = Path(self.path("c.ass"))
        captions.write_ass([captions.Cue(0, 1, ["x"])], path, self.style, 1080, 1920)
        text = path.read_text(encoding="utf-8")
        self.assertIn("PlayResX: 1080", text)
        self.assertIn("PlayResY: 1920", text)

    def test_two_lines_become_a_hard_break(self):
        path = Path(self.path("c.ass"))
        captions.write_ass([captions.Cue(0, 1, ["une", "deux"])], path, self.style,
                           1080, 1920)
        self.assertIn("une\\Ndeux", path.read_text(encoding="utf-8"))

    def test_colour_conversion_is_bgr(self):
        self.assertEqual(captions._ass_colour("#FFFFFF"), "&H00FFFFFF")
        self.assertEqual(captions._ass_colour("#4C9AFF"), "&H00FF9A4C")


@requires_ffmpeg
class CueBuildingTests(TempDirCase):
    def _plan(self):
        clip = make_clip(self.path("clip.mp4"), duration=5.0)
        plan = EditPlan(minimal_plan(clip), base_dir=self.tmp)
        return plan

    class _Track(object):
        def __init__(self, durations):
            self.durations = durations

        def by_scene(self, scene_id):
            if scene_id not in self.durations:
                return None
            return {"scene": scene_id, "duration": self.durations[scene_id],
                    "wav": "x.wav"}

    def test_cues_sit_inside_their_scene(self):
        plan = self._plan()
        track = self._Track({"hook": 1.4, "proof": 1.8, "cta": 1.2})
        for scene in plan.scenes:
            scene.voice_duration = track.durations[scene.id]
        resolve_timeline(plan)
        cues = captions.build_cues(plan, track)
        self.assertTrue(cues)
        for cue in cues:
            scene = next(s for s in plan.scenes if s.id == cue.scene)
            self.assertGreaterEqual(cue.start, scene.start_time - 0.001)
            self.assertLessEqual(cue.end, scene.start_time + scene.duration + 0.001)

    def test_cues_never_overlap_and_are_long_enough(self):
        plan = self._plan()
        track = self._Track({"hook": 1.4, "proof": 2.6, "cta": 1.2})
        for scene in plan.scenes:
            scene.voice_duration = track.durations[scene.id]
        resolve_timeline(plan)
        cues = captions.build_cues(plan, track)
        for index, cue in enumerate(cues):
            self.assertGreater(cue.duration, 0.05)
            if index:
                self.assertGreaterEqual(cue.start, cues[index - 1].end - 0.001)

    def test_a_scene_without_voice_gets_no_cue(self):
        plan = self._plan()
        plan.scenes[1].voice = ""
        track = self._Track({"hook": 1.4, "cta": 1.2})
        for scene in plan.scenes:
            scene.voice_duration = track.durations.get(scene.id, 0.0)
        resolve_timeline(plan)
        cues = captions.build_cues(plan, track)
        self.assertEqual({cue.scene for cue in cues}, {"hook", "cta"})


if __name__ == "__main__":
    unittest.main()


class ShortCueTests(unittest.TestCase):
    def test_a_cue_too_short_takes_the_moment_from_the_next(self):
        """The words are timed on the voice: two quick ones once failed our own check."""
        first = captions.Cue(4.49, 5.157, ["C'est ta"], "a")
        cues = captions._enforce_minimums([first, captions.Cue(5.157, 6.754, ["lue"], "a")])
        self.assertAlmostEqual(cues[0].duration, captions.MIN_CUE_DURATION)
        self.assertEqual(cues[1].start, cues[0].end)

    def test_but_never_from_one_that_has_none_to_spare(self):
        cues = captions._enforce_minimums([captions.Cue(0.0, 0.5, ["un"], "a"),
                                           captions.Cue(0.5, 1.3, ["deux"], "a")])
        self.assertEqual((cues[0].end, cues[1].start), (0.5, 0.5))


class OrphanChunkTests(unittest.TestCase):
    """A block must not end on one word held alone under the proof."""

    def test_a_trailing_word_is_given_company(self):
        chunks = captions.split_text(
            "Une commande vérifie la machine : encodage, sous-titres, voix."
        )
        self.assertGreaterEqual(len(chunks[-1]), captions.MIN_CHUNK_CHARS)
        self.assertIn("voix", chunks[-1])

    def test_rebalancing_never_breaks_the_two_line_ceiling(self):
        for text in (
            "Une commande vérifie la machine : encodage, sous-titres, voix.",
            "La sortie n'est pas rejouée ni inventée : c'est le texte réel "
            "d'une exécution de la suite de tests, gardé tel quel.",
            "À toi de jouer : une capture, un plan JSON, et une vidéo prête.",
        ):
            for chunk in captions.split_text(text):
                with self.subTest(chunk=chunk):
                    lines = captions.wrap(chunk)
                    self.assertLessEqual(len(lines), captions.MAX_LINES)

    def test_nothing_is_lost_or_invented(self):
        text = "Une commande vérifie la machine : encodage, sous-titres, voix."
        self.assertEqual(" ".join(captions.split_text(text)), text)

    def test_a_single_short_block_is_left_alone(self):
        self.assertEqual(captions.split_text("OK."), ["OK."])
