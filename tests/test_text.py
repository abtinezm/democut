"""On-screen text rules: French accents, and never the same sentence twice.

Both defects were found by a human looking at rendered frames, not by the
suite. These tests exist so the next regression is caught before a render.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from democut import text as text_module
from democut.plan import EditPlan, PlanError

REPO_ROOT = Path(__file__).resolve().parent.parent

# Every plan DemoCut ships. These are the frames a reviewer actually sees.
SHIPPED_PLANS = sorted(
    list(REPO_ROOT.glob("demo/edit-plan.json"))
    + list(REPO_ROOT.glob("examples/*/edit-plan.json"))
)


def shipped(path, raw=None):
    """That plan, whether or not its rushes were generated here: only its text is judged."""
    raw = raw or json.loads(path.read_text(encoding="utf-8"))
    with mock.patch("democut.plan.Path.is_file", return_value=True):
        return EditPlan(raw, base_dir=str(path.parent))


class MissingAccentTests(unittest.TestCase):
    def test_the_labels_that_shipped_de_accented_are_caught(self):
        # The exact strings a human review found on the rendered frames.
        for written, expected in (
            ("DEMO SYNTHETIQUE", "DÉMO"),
            ("CLIP GENERE, NON FILME", "GÉNÉRÉ"),
            ("COMMANDE REELLE", "RÉELLE"),
        ):
            with self.subTest(written=written):
                found = text_module.missing_accents(written)
                self.assertTrue(found, "%r was not flagged" % written)
                self.assertIn(expected, [item[1] for item in found])

    def test_properly_accented_text_is_not_flagged(self):
        for value in ("DÉMO SYNTHÉTIQUE - CLIP GÉNÉRÉ, NON FILMÉ",
                      "COMMANDE RÉELLE - EXTRAITS VERBATIM",
                      "Préparer la démo", "la preuve", "ce que tu récupères"):
            with self.subTest(value=value):
                self.assertEqual(text_module.missing_accents(value), [])

    def test_casing_is_reported_the_way_it_was_written(self):
        self.assertEqual(text_module.missing_accents("Demo"), [("Demo", "Démo")])
        self.assertEqual(text_module.missing_accents("DEMO"), [("DEMO", "DÉMO")])

    def test_unrelated_words_are_left_alone(self):
        self.assertEqual(text_module.missing_accents("DemoCut render final.mp4"), [])

    def test_uppercasing_a_label_keeps_its_accents(self):
        # Nothing in the renderer strips accents: _label_filters upper-cases
        # the label, and str.upper() is accent-preserving.
        self.assertEqual("démo réelle".upper(), "DÉMO RÉELLE")


class ShippedPlanAccentTests(unittest.TestCase):
    def test_at_least_one_plan_is_checked(self):
        self.assertGreaterEqual(len(SHIPPED_PLANS), 4)

    def test_no_shipped_plan_puts_a_de_accented_word_on_screen(self):
        for path in SHIPPED_PLANS:
            with self.subTest(plan=str(path.relative_to(REPO_ROOT))):
                plan = shipped(path)
                self.assertEqual(
                    plan.deaccented_labels(), [],
                    "%s renders French text without its accents"
                    % path.relative_to(REPO_ROOT),
                )

    def test_a_de_accented_label_is_reported_as_an_editorial_warning(self):
        raw = json.loads(SHIPPED_PLANS[0].read_text(encoding="utf-8"))
        raw["source_label"] = "DEMO SYNTHETIQUE - CLIP GENERE"
        plan = shipped(SHIPPED_PLANS[0], raw)
        warnings = plan.editorial_warnings()
        self.assertTrue(any("accents" in warning for warning in warnings), warnings)


class DuplicateTests(unittest.TestCase):
    def test_a_title_repeating_its_own_voice_line_is_a_duplicate(self):
        problems = text_module.duplicates(
            [("title", "Ta démo brute en TikTok vertical")],
            "Ta démo brute en TikTok vertical.",
        )
        self.assertTrue(problems)
        self.assertIn("twice", problems[0])

    def test_punctuation_and_case_do_not_hide_a_duplicate(self):
        self.assertTrue(
            text_module.duplicates([("title", "Une capture d'app en TikTok")],
                                   "UNE CAPTURE D'APP EN TIKTOK !")
        )

    def test_the_accent_list_has_no_ambiguous_entry(self):
        # Rebuilding it raises if two words differ only by their accents.
        self.assertEqual(text_module._accent_map(), text_module.ACCENT_MAP)

    def test_a_short_echo_is_allowed(self):
        # "la preuve" as a chip and in the narration is an echo, not a repeat.
        self.assertEqual(
            text_module.duplicates([("label", "la preuve")], "Et voici la preuve."),
            [],
        )

    def test_different_wording_passes(self):
        self.assertEqual(
            text_module.duplicates([("headline", "D'une commande au fichier")],
                                   "Une capture brute, et voilà le fichier."),
            [],
        )

    def test_two_on_screen_fields_repeating_each_other_are_caught(self):
        self.assertTrue(
            text_module.duplicates(
                [("title", "Capture le terminal, pas l'écran"),
                 ("subtitle", "capture le terminal, pas l'écran")],
                "",
            )
        )

    def test_the_plan_refuses_a_scene_that_says_it_twice(self):
        raw = json.loads(SHIPPED_PLANS[0].read_text(encoding="utf-8"))
        raw["scenes"][-1]["voice"] = raw["scenes"][-1]["title"] + "."
        with self.assertRaises(PlanError) as caught:
            shipped(SHIPPED_PLANS[0], raw)
        self.assertTrue(any("twice" in problem for problem in caught.exception.problems))

    def test_no_shipped_plan_says_anything_twice(self):
        # Constructing the plan is the check; this names the intent.
        for path in SHIPPED_PLANS:
            with self.subTest(plan=str(path.relative_to(REPO_ROOT))):
                shipped(path)


if __name__ == "__main__":
    unittest.main()
