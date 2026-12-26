"""The command line: the only entry point, identical on every OS."""

from __future__ import annotations

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tests.helpers import (
    TempDirCase,
    make_clip,
    make_voice_file,
    minimal_plan,
    requires_ffmpeg,
)

from democut import cli


def run_cli(args):
    """Invoke the CLI in-process and capture both streams and the exit code."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(args)
    return code, out.getvalue(), err.getvalue()


class ParserTests(unittest.TestCase):
    def test_the_documented_commands_exist(self):
        parser = cli.build_parser()
        actions = [
            action for action in parser._actions
            if hasattr(action, "choices") and action.choices
        ]
        commands = set(actions[0].choices)
        self.assertEqual(commands, {"doctor", "pictures",
                                    "inspect", "render", "qa", "hooks",
                                    "motion-props", "assets", "voices", "script",
                                    "style", "mcp", "serve", "studio", "connect",
                                    "openapi", "app", "do", "radar", "film"})

    def test_no_command_prints_help_and_fails(self):
        code, out, _ = run_cli([])
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("usage", out.lower())


@requires_ffmpeg
class DoctorTests(TempDirCase):
    def test_doctor_reports_real_capabilities(self):
        code, out, _ = run_cli(["doctor"])
        self.assertIn(code, (cli.EXIT_OK, cli.EXIT_QA_REVIEW))
        self.assertIn("ffmpeg", out)
        self.assertIn("encode_h264_aac", out)
        self.assertIn("burn_subtitles_libass", out)

    def test_doctor_json_is_machine_readable(self):
        code, out, _ = run_cli(["doctor", "--json"])
        report = json.loads(out)
        self.assertIn("platform", report)
        self.assertIn("checks", report)
        self.assertIn("voice", report)
        self.assertTrue(report["fonts"]["fonts"])

    def test_doctor_does_not_claim_a_browser_was_launched(self):
        _, out, _ = run_cli(["doctor", "--json"])
        report = json.loads(out)
        check = next(c for c in report["checks"] if c["name"] == "motion_engine")
        if report["motion"]["available"]:
            self.assertIn("browser launch unverified", check["detail"])
            self.assertNotIn("ready via", check["detail"])

    def test_doctor_states_the_ffprobe_situation(self):
        code, out, _ = run_cli(["doctor", "--json"])
        report = json.loads(out)
        if report["ffmpeg"]["ffprobe"] is None:
            self.assertIsNotNone(report["ffmpeg"]["ffprobe_fallback"])
        names = {check["name"] for check in report["checks"]}
        self.assertIn("probe_without_ffprobe", names)


@requires_ffmpeg
class InspectTests(TempDirCase):
    def test_inspect_prints_metadata_and_writes_a_sheet(self):
        clip = make_clip(self.path("rush.mp4"), width=1600, height=900, duration=4.0)
        out_dir = self.path("inspected")
        code, out, _ = run_cli(["inspect", clip, "--out", out_dir, "--grid", "3x2"])
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("1600x900", out)
        self.assertTrue(Path(out_dir, "contact-sheet.jpg").is_file())
        self.assertTrue(Path(out_dir, "inspect.json").is_file())

    def test_inspect_reports_rotation(self):
        clip = make_clip(self.path("rot.mp4"), width=1600, height=900, duration=1.0,
                         rotation=90)
        code, out, _ = run_cli(["inspect", clip, "--fast"])
        self.assertIn("rotation", out)
        self.assertIn("900x1600", out)

    def test_inspect_says_it_cannot_look_at_the_sheet(self):
        clip = make_clip(self.path("rush.mp4"), duration=2.0)
        out_dir = self.path("i2")
        code, out, _ = run_cli(["inspect", clip, "--out", out_dir])
        self.assertIn("cannot look at it", out)

    def test_inspect_does_not_touch_the_source(self):
        clip = make_clip(self.path("rush.mp4"), duration=2.0)
        before = Path(clip).stat()
        run_cli(["inspect", clip, "--out", self.path("i3")])
        after = Path(clip).stat()
        self.assertEqual(before.st_size, after.st_size)
        self.assertEqual(before.st_mtime, after.st_mtime)


@requires_ffmpeg
class RenderCommandTests(TempDirCase):
    def _write_plan(self, raw, name="edit-plan.json"):
        path = Path(self.path(name))
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_an_invalid_plan_is_rejected_with_every_reason(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0)
        raw = minimal_plan(clip)
        raw["version"] = 9
        del raw["scenes"][1]["evidence"]
        plan_path = self._write_plan(raw)
        code, out, err = run_cli(["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o")])
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("edit plan rejected", err)
        self.assertIn("version", err)
        self.assertIn("evidence", err)

    def test_a_short_render_exits_with_the_qa_failure_code(self):
        clip = make_clip(self.path("clip.mp4"), duration=3.0, audio=False)
        voices = Path(self.tmp) / "voices"
        voices.mkdir()
        for scene_id in ("hook", "proof", "cta"):
            make_voice_file(voices / ("%s.wav" % scene_id), 1.0)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "files"}
        plan_path = self._write_plan(raw)
        code, out, err = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o"),
             "--voice-engine", "files", "--voice-dir", str(voices), "--crf", "32"]
        )
        # Technically correct but far too short: QA fails, the exit code says so.
        self.assertEqual(code, cli.EXIT_QA_FAIL)
        self.assertIn("QA FAIL", out)
        self.assertTrue(Path(self.path("o"), "final.mp4").is_file())

    def test_no_qa_skips_the_gate(self):
        clip = make_clip(self.path("clip.mp4"), duration=3.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan_path = self._write_plan(raw)
        code, out, _ = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o2"),
             "--voice-engine", "none", "--no-qa", "--crf", "32"]
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertNotIn("QA", out)

    def test_editorial_warnings_are_printed_without_blocking(self):
        clip = make_clip(self.path("clip.mp4"), duration=3.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        raw["scenes"][0]["voice"] = "Trois fois plus rapide, 80 % de temps gagné."
        plan_path = self._write_plan(raw)
        code, out, err = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o3"),
             "--voice-engine", "none", "--no-qa", "--crf", "32"]
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("states a figure", err)

    def test_a_source_with_accents_and_apostrophes_renders(self):
        clip = make_clip(self.path("démo d'été — rush #1.mp4"), duration=3.0,
                         audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan_path = self._write_plan(raw, "plan d'été.json")
        code, out, _ = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", self.path("sortie d'été"),
             "--voice-engine", "none", "--no-qa", "--crf", "32"]
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertTrue(Path(self.path("sortie d'été"), "final.mp4").is_file())


@requires_ffmpeg
class DraftFinalCacheTests(TempDirCase):
    def _write_plan(self, raw, name="edit-plan.json"):
        path = Path(self.path(name))
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_draft_mode_skips_qa_by_default_even_when_it_would_fail(self):
        clip = make_clip(self.path("clip.mp4"), duration=3.0, audio=False)
        voices = Path(self.tmp) / "voices"
        voices.mkdir()
        for scene_id in ("hook", "proof", "cta"):
            make_voice_file(voices / ("%s.wav" % scene_id), 1.0)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "files"}
        plan_path = self._write_plan(raw)
        # This exact plan fails QA in --final mode (test above); --draft must
        # not block on it.
        code, out, _ = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o"), "--draft",
             "--voice-engine", "files", "--voice-dir", str(voices)]
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("draft mode", out)
        self.assertNotIn("QA", out)

    def test_draft_mode_still_runs_qa_with_explicit_qa_flag(self):
        clip = make_clip(self.path("clip.mp4"), duration=3.0, audio=False)
        voices = Path(self.tmp) / "voices"
        voices.mkdir()
        for scene_id in ("hook", "proof", "cta"):
            make_voice_file(voices / ("%s.wav" % scene_id), 1.0)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "files"}
        plan_path = self._write_plan(raw)
        code, out, _ = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o"), "--draft", "--qa",
             "--voice-engine", "files", "--voice-dir", str(voices)]
        )
        self.assertEqual(code, cli.EXIT_QA_FAIL)
        self.assertIn("QA FAIL", out)

    def test_final_is_the_default_and_runs_qa(self):
        clip = make_clip(self.path("clip.mp4"), duration=3.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan_path = self._write_plan(raw)
        code, out, _ = run_cli(["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o")])
        self.assertIn("final mode", out)

    def test_draft_and_final_are_mutually_exclusive(self):
        with self.assertRaises(SystemExit):
            cli.build_parser().parse_args(["render", "plan.json", "--draft", "--final"])

    def test_re_render_reports_cache_reuse(self):
        # Per-scene segments only exist in the FFmpeg engine; the motion engine
        # hands the whole timeline to Remotion in one pass and caches only the
        # voice, so the engine is pinned rather than left to the machine.
        clip = make_clip(self.path("clip.mp4"), duration=3.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan_path = self._write_plan(raw)
        out_dir = self.path("o")
        run_cli(["render", plan_path, "--engine", "ffmpeg", "--out", out_dir, "--no-qa"])
        code, out, _ = run_cli(["render", plan_path, "--engine", "ffmpeg", "--out", out_dir, "--no-qa"])
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("3 reused", out)
        self.assertIn("ffmpeg engine", out)

    def test_no_cache_flag_reports_nothing_reused(self):
        clip = make_clip(self.path("clip.mp4"), duration=3.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan_path = self._write_plan(raw)
        out_dir = self.path("o")
        run_cli(["render", plan_path, "--engine", "ffmpeg", "--out", out_dir, "--no-qa"])
        code, out, _ = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", out_dir, "--no-qa", "--no-cache"]
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertIn("0 reused", out)


@requires_ffmpeg
class BrandCommandTests(TempDirCase):
    def _write_plan(self, raw, name="edit-plan.json"):
        path = Path(self.path(name))
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def _write_brand(self, data, name="brand.json"):
        path = Path(self.path(name))
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_an_invalid_brand_profile_is_rejected(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan_path = self._write_plan(raw)
        brand_path = self._write_brand({"colours": {"sparkle": "#FF0000"}})
        code, out, err = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o"), "--no-qa",
             "--brand", brand_path]
        )
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("brand profile rejected", err)

    def test_a_valid_brand_profile_renders(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan_path = self._write_plan(raw)
        brand_path = self._write_brand({"colours": {"accent": "#00FF99"}})
        code, out, _ = run_cli(
            ["render", plan_path, "--engine", "ffmpeg", "--out", self.path("o"), "--no-qa",
             "--brand", brand_path]
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertTrue(Path(self.path("o"), "final.mp4").is_file())


@requires_ffmpeg
class HooksCommandTests(TempDirCase):
    def _write_plan(self, raw, name="edit-plan.json"):
        path = Path(self.path(name))
        path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def _plan_with_variants(self, clip):
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        raw["hook_variants"] = [
            {"id": "a", "type": "title", "title": "Angle A",
             "voice": "Premiere accroche.", "tail": 0.1, "emoji": "eyes",
             "evidence": "framing, no factual claim"},
            {"id": "b", "type": "title", "title": "Angle B",
             "voice": "Deuxieme accroche.", "tail": 0.1,
             "evidence": "framing, no factual claim"},
        ]
        return raw

    def test_renders_one_clip_per_variant(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0, audio=False)
        plan_path = self._write_plan(self._plan_with_variants(clip))
        out_dir = self.path("hooks")
        code, out, err = run_cli(
            ["hooks", plan_path, "--out", out_dir, "--voice-engine", "none"]
        )
        self.assertEqual(code, cli.EXIT_OK)
        self.assertTrue(Path(out_dir, "hook-a.mp4").is_file())
        self.assertIn("warning (a): scene a: its emoji, logos and web pictures need the motion", err)
        self.assertTrue(Path(out_dir, "hook-b.mp4").is_file())
        self.assertIn("hook-a.mp4", out)
        self.assertIn("hook-b.mp4", out)

    def test_json_output_lists_every_variant(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0, audio=False)
        plan_path = self._write_plan(self._plan_with_variants(clip))
        out_dir = self.path("hooks")
        code, out, _ = run_cli(
            ["hooks", plan_path, "--out", out_dir, "--voice-engine", "none", "--json"]
        )
        self.assertEqual(code, cli.EXIT_OK)
        results = json.loads(out)
        self.assertEqual({item["id"] for item in results}, {"a", "b"})

    def test_a_plan_without_variants_is_rejected(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0, audio=False)
        raw = minimal_plan(clip)
        raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
        plan_path = self._write_plan(raw)
        code, out, err = run_cli(
            ["hooks", plan_path, "--out", self.path("hooks"), "--voice-engine", "none"]
        )
        self.assertEqual(code, cli.EXIT_ERROR)
        self.assertIn("no hook_variants", err)

    def test_the_main_plan_is_unaffected_by_rendering_hooks(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0, audio=False)
        plan_path = self._write_plan(self._plan_with_variants(clip))
        out_dir = self.path("hooks")
        run_cli(["hooks", plan_path, "--out", out_dir, "--voice-engine", "none"])
        self.assertFalse(Path(out_dir, "final.mp4").exists())


@requires_ffmpeg
class QaCommandTests(TempDirCase):
    def test_qa_on_a_missing_file_fails(self):
        code, out, _ = run_cli(["qa", self.path("nope.mp4")])
        self.assertEqual(code, cli.EXIT_QA_FAIL)
        self.assertIn("FAIL", out)

    def test_qa_json_output(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0)
        code, out, _ = run_cli(["qa", clip, "--json", "--no-frames"])
        report = json.loads(out)
        self.assertIn("checks", report)
        self.assertEqual(report["status"], "fail")  # not a 1080x1920 export


if __name__ == "__main__":
    unittest.main()
