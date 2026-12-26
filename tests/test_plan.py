"""Plan validation: the negative cases matter more than the happy path."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path

from tests.helpers import TempDirCase, minimal_plan, requires_ffmpeg, make_clip

from democut import plan_schema
from democut.plan import (
    EditPlan,
    PlanError,
    format_timecode,
    parse_timecode,
    resolve_timeline,
)


class TimecodeTests(unittest.TestCase):
    def test_accepts_the_documented_forms(self):
        self.assertAlmostEqual(parse_timecode("00:00:02.500"), 2.5)
        self.assertAlmostEqual(parse_timecode("01:02:03"), 3723.0)
        self.assertAlmostEqual(parse_timecode("02:03.250"), 123.25)
        self.assertAlmostEqual(parse_timecode("7.5"), 7.5)
        self.assertAlmostEqual(parse_timecode(4), 4.0)
        self.assertAlmostEqual(parse_timecode("00:00:02,500"), 2.5)

    def test_rejects_invalid_timecodes(self):
        for bad in ["", "abc", "00:99:00", "-1", "1:2:3:4", None, True, "0:60:00", "1:2.5.6"]:
            with self.assertRaises(PlanError, msg="should reject %r" % (bad,)):
                parse_timecode(bad)

    def test_round_trip(self):
        self.assertEqual(format_timecode(2.5), "00:00:02.500")
        self.assertAlmostEqual(parse_timecode(format_timecode(123.25)), 123.25)


@requires_ffmpeg
class PlanValidationTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.clip = make_clip(self.path("clip.mp4"), duration=4.0)

    def build(self, raw):
        return EditPlan(raw, base_dir=self.tmp)

    def test_minimal_plan_is_valid(self):
        plan = self.build(minimal_plan(self.clip))
        self.assertEqual([s.id for s in plan.scenes], ["hook", "proof", "cta"])
        self.assertEqual(plan.scenes[1].type, "capture")
        self.assertGreater(plan.total_duration, 0)

    def test_a_focus_is_read_again_as_it_was_written(self):
        """The Studio reads the plan of a finished video: it once refused its own."""
        raw = minimal_plan(self.clip)
        raw["scenes"][1]["focus"] = {"x": 0, "y": 0, "w": 160, "h": 120}
        plan = self.build(raw)
        again = self.build(plan.to_dict())
        self.assertEqual(again.to_dict(), plan.to_dict())
        self.assertEqual(again.scenes[1].fit, "contain")

    def test_a_length_nobody_would_watch_is_refused(self):
        schema = plan_schema.schema()
        for field, value, said in (("voice", "mot " * 10000, "split it into scenes"),
                                   ("min_duration", 1e308, "expected 0 to 120"),
                                   ("max_duration", 1e308, "120")):
            raw = minimal_plan(self.clip)
            raw["scenes"][1][field] = value
            with self.assertRaises(PlanError) as ctx:
                self.build(raw)
            self.assertIn(said, "\n".join(ctx.exception.problems))
            self.assertRegex(json.dumps(schema), r'"%s": \{[^{}]*"max' % field)

    def test_reports_every_problem_at_once(self):
        raw = minimal_plan(self.clip)
        raw["version"] = 2
        del raw["scenes"][0]["title"]
        raw["scenes"][1]["out"] = "00:00:00.000"
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        joined = "\n".join(ctx.exception.problems)
        self.assertIn("version", joined)
        self.assertIn("title", joined)
        self.assertIn("must be after in", joined)

    def test_out_before_in_is_rejected(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][1]["in"] = "00:00:03.000"
        raw["scenes"][1]["out"] = "00:00:01.000"
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("must be after in" in p for p in ctx.exception.problems))

    def test_invalid_timecode_in_scene_is_rejected(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][1]["out"] = "deux secondes"
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("not a valid timecode" in p for p in ctx.exception.problems))

    def test_missing_source_file_is_rejected(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][1]["source"] = "does-not-exist.mov"
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("file not found" in p for p in ctx.exception.problems))

    def test_evidence_is_required(self):
        raw = minimal_plan(self.clip)
        del raw["scenes"][1]["evidence"]
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("evidence" in p for p in ctx.exception.problems))

    def test_plan_without_proof_scene_is_rejected(self):
        raw = minimal_plan(self.clip)
        raw["scenes"] = [raw["scenes"][0], raw["scenes"][2]]
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("no proof scene" in p for p in ctx.exception.problems))

    def test_plan_must_end_on_a_cta(self):
        raw = minimal_plan(self.clip)
        raw["scenes"] = raw["scenes"][:2]
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("must be a cta" in p for p in ctx.exception.problems))

    def test_duplicate_scene_ids_are_rejected(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][1]["id"] = "hook"
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("duplicate id" in p for p in ctx.exception.problems))

    def test_negative_mask_is_rejected(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][1]["masks"] = [{"x": -5, "y": 0, "w": 10, "h": 10}]
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("must not be negative" in p for p in ctx.exception.problems))

    def test_zero_sized_zoom_is_rejected(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][1]["zoom"] = {"x": 0, "y": 0, "w": 0, "h": 100}
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("must be positive" in p for p in ctx.exception.problems))

    def test_terminal_scene_requires_lines(self):
        raw = minimal_plan(self.clip)
        raw["scenes"].insert(
            2,
            {
                "id": "term",
                "type": "terminal",
                "lines": [],
                "evidence": "real session output",
            },
        )
        with self.assertRaises(PlanError) as ctx:
            self.build(raw)
        self.assertTrue(any("non-empty list" in p for p in ctx.exception.problems))

    def test_paths_with_accents_spaces_and_quotes(self):
        awkward = self.path("démo d'été — rush #1.mp4")
        make_clip(awkward, duration=2.0)
        raw = minimal_plan(awkward)
        plan = self.build(raw)
        self.assertTrue(os.path.isfile(plan.scenes[1].source))

    def test_relative_sources_resolve_against_the_plan_directory(self):
        raw = minimal_plan("clip.mp4")
        plan_path = self.path("edit-plan.json")
        with open(plan_path, "w", encoding="utf-8") as handle:
            json.dump(raw, handle)
        plan = EditPlan.load(plan_path)
        self.assertEqual(Path(plan.scenes[1].source).resolve(), Path(self.clip).resolve())

    def test_invalid_json_is_reported_as_a_plan_error(self):
        plan_path = self.path("broken.json")
        with open(plan_path, "w", encoding="utf-8") as handle:
            handle.write("{ not json")
        with self.assertRaises(PlanError):
            EditPlan.load(plan_path)


@requires_ffmpeg
class TimelineTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.clip = make_clip(self.path("clip.mp4"), duration=6.0)

    def test_capture_scene_keeps_its_full_in_out_range(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][1]["out"] = "00:00:05.000"
        plan = EditPlan(raw, base_dir=self.tmp)
        self.assertAlmostEqual(plan.scenes[1].duration, 5.0, places=2)

    def test_voice_longer_than_content_extends_the_scene(self):
        raw = minimal_plan(self.clip)
        plan = EditPlan(raw, base_dir=self.tmp)
        plan.scenes[1].voice_duration = 6.0
        resolve_timeline(plan)
        self.assertGreater(plan.scenes[1].duration, 6.0)

    def test_scene_boundaries_land_on_whole_frames(self):
        plan = EditPlan(minimal_plan(self.clip), base_dir=self.tmp)
        for scene in plan.scenes:
            frames = scene.duration * 30
            self.assertAlmostEqual(frames, round(frames), places=4)

    def test_start_times_are_cumulative(self):
        plan = EditPlan(minimal_plan(self.clip), base_dir=self.tmp)
        self.assertEqual(plan.scenes[0].start_time, 0.0)
        self.assertAlmostEqual(
            plan.scenes[1].start_time, plan.scenes[0].duration, places=4
        )

    def test_editorial_warning_for_an_unsourced_number(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][0]["voice"] = "Trois fois plus rapide, 80 % de temps en moins."
        raw["scenes"][0]["evidence"] = "framing, no factual claim"
        plan = EditPlan(raw, base_dir=self.tmp)
        warnings = plan.editorial_warnings()
        self.assertTrue(any("states a figure" in w for w in warnings))

    def test_no_warning_when_the_number_is_sourced(self):
        raw = minimal_plan(self.clip)
        raw["scenes"][0]["voice"] = "La commande rend 1 fichier."
        raw["scenes"][0]["evidence"] = "out/final.mp4 at 00:00:03"
        plan = EditPlan(raw, base_dir=self.tmp)
        self.assertEqual(plan.unsourced_numbers(), [])


@requires_ffmpeg
class ExplicitFieldTests(TempDirCase):
    """Which top-level fields a plan set explicitly: a brand profile only
    fills in what is missing here."""

    def setUp(self):
        super().setUp()
        self.clip = make_clip(self.path("clip.mp4"), duration=4.0)

    def test_an_omitted_voice_block_is_not_explicit(self):
        raw = minimal_plan(self.clip)
        del raw["voice"]
        plan = EditPlan(raw, base_dir=self.tmp)
        self.assertFalse(plan.explicit["voice_name"])
        self.assertFalse(plan.explicit["voice_rate"])
        self.assertFalse(plan.explicit["voice_engine"])

    def test_a_named_voice_field_is_explicit(self):
        raw = minimal_plan(self.clip)
        raw["voice"] = {"name": "Thomas"}
        plan = EditPlan(raw, base_dir=self.tmp)
        self.assertTrue(plan.explicit["voice_name"])
        self.assertFalse(plan.explicit["voice_rate"])
        self.assertFalse(plan.explicit["voice_engine"])

    def test_an_empty_source_label_is_not_explicit(self):
        raw = minimal_plan(self.clip)
        raw["source_label"] = ""
        plan = EditPlan(raw, base_dir=self.tmp)
        self.assertFalse(plan.explicit["source_label"])

    def test_a_real_source_label_is_explicit(self):
        raw = minimal_plan(self.clip)
        raw["source_label"] = "DEMO"
        plan = EditPlan(raw, base_dir=self.tmp)
        self.assertTrue(plan.explicit["source_label"])


@requires_ffmpeg
class HookVariantTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.clip = make_clip(self.path("clip.mp4"), duration=4.0)

    def _raw(self, variants):
        raw = minimal_plan(self.clip)
        raw["hook_variants"] = variants
        return raw

    def _variant(self, **overrides):
        variant = {
            "id": "a",
            "type": "title",
            "title": "Une promesse",
            "voice": "Voici la promesse.",
            "evidence": "framing, no factual claim",
        }
        variant.update(overrides)
        return variant

    def test_a_valid_variant_parses(self):
        plan = EditPlan(self._raw([self._variant()]), base_dir=self.tmp)
        self.assertEqual(len(plan.hook_variants), 1)
        self.assertEqual(plan.hook_variants[0].id, "a")

    def test_several_variants_parse_independently(self):
        raw = self._raw([self._variant(id="a"), self._variant(id="b", title="Autre angle")])
        plan = EditPlan(raw, base_dir=self.tmp)
        self.assertEqual([v.id for v in plan.hook_variants], ["a", "b"])

    def test_a_variant_without_voice_is_rejected(self):
        variant = self._variant()
        del variant["voice"]
        with self.assertRaises(PlanError):
            EditPlan(self._raw([variant]), base_dir=self.tmp)

    def test_duplicate_variant_ids_are_rejected(self):
        raw = self._raw([self._variant(id="a"), self._variant(id="a")])
        with self.assertRaises(PlanError):
            EditPlan(raw, base_dir=self.tmp)

    def test_an_empty_list_is_rejected(self):
        with self.assertRaises(PlanError):
            EditPlan(self._raw([]), base_dir=self.tmp)

    def test_not_a_list_is_rejected(self):
        with self.assertRaises(PlanError):
            EditPlan(self._raw({"id": "a"}), base_dir=self.tmp)

    def test_a_plan_without_hook_variants_has_an_empty_list(self):
        plan = EditPlan(minimal_plan(self.clip), base_dir=self.tmp)
        self.assertEqual(plan.hook_variants, [])

    def test_variants_get_a_provisional_duration_at_parse_time(self):
        plan = EditPlan(self._raw([self._variant()]), base_dir=self.tmp)
        self.assertGreater(plan.hook_variants[0].duration, 0.0)

    def test_variants_are_not_part_of_the_main_timeline(self):
        plan = EditPlan(self._raw([self._variant()]), base_dir=self.tmp)
        main_ids = [scene.id for scene in plan.scenes]
        self.assertNotIn("a", main_ids)

    def test_round_trips_through_to_dict_and_back(self):
        raw = self._raw([self._variant(id="a"), self._variant(id="b")])
        plan = EditPlan(raw, base_dir=self.tmp)
        dumped = plan.to_dict()
        self.assertEqual(len(dumped["hook_variants"]), 2)
        reloaded = EditPlan(dumped, base_dir=self.tmp)
        self.assertEqual([v.id for v in reloaded.hook_variants], ["a", "b"])

    def test_editorial_warning_when_a_variant_runs_long(self):
        raw = self._raw([self._variant(min_duration=3.0)])
        plan = EditPlan(raw, base_dir=self.tmp)
        warnings = plan.editorial_warnings()
        self.assertTrue(any("hook variant a runs to" in w for w in warnings))


if __name__ == "__main__":
    unittest.main()
