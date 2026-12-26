"""QA: it must catch a bad export, and must never hand out a default pass."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.helpers import TempDirCase, make_clip, make_voice_file, requires_ffmpeg

from democut import captions, ffmpeg, qa as qa_module
from democut import render as render_module
from democut.plan import EditPlan


def short_plan(tmp, clip, voices, **overrides):
    raw = {
        "version": 1,
        "project": "qa",
        "language": "fr",
        "preset": "studio",
        "voice": {"name": "Jacques", "rate": 180, "engine": "files"},
        "scenes": [
            {"id": "hook", "type": "title", "title": "Promesse",
             "voice": "La promesse.", "tail": 0.12,
             "evidence": "framing, no factual claim"},
            {"id": "proof", "type": "capture", "source": clip,
             "in": "00:00:00.000", "out": "00:00:02.000",
             "focus": {"x": 200, "y": 120, "w": 600, "h": 340},
             "voice": "La preuve.", "evidence": "capture 00:00:00-00:00:02"},
            {"id": "cta", "type": "cta", "title": "À toi",
             "voice": "À toi de jouer.", "evidence": "framing, no factual claim"},
        ],
    }
    raw.update(overrides)
    return EditPlan(raw, base_dir=str(tmp))


class StatusTests(unittest.TestCase):
    def test_an_empty_report_is_not_a_pass(self):
        report = qa_module.Report(Path("nothing.mp4"))
        self.assertEqual(report.status, qa_module.REVIEW)

    def test_the_worst_check_decides(self):
        report = qa_module.Report(Path("x.mp4"))
        report.add("a", qa_module.PASS, "fine")
        self.assertEqual(report.status, qa_module.PASS)
        report.add("b", qa_module.REVIEW, "hmm")
        self.assertEqual(report.status, qa_module.REVIEW)
        report.add("c", qa_module.FAIL, "broken")
        self.assertEqual(report.status, qa_module.FAIL)

    def test_a_missing_file_fails(self):
        report = qa_module.run(Path("does-not-exist.mp4"), write=False)
        self.assertEqual(report.status, qa_module.FAIL)


@requires_ffmpeg
class QaAgainstRealRendersTests(TempDirCase):
    def setUp(self):
        super().setUp()
        self.clip = make_clip(self.path("rush.mp4"), width=1280, height=720,
                              duration=4.0, audio=False)
        self.voices = Path(self.tmp) / "voices"
        self.voices.mkdir()
        for scene_id in ("hook", "proof", "cta"):
            make_voice_file(self.voices / ("%s.wav" % scene_id), 1.2)

    def _render(self, **overrides):
        plan = short_plan(self.tmp, self.clip, self.voices, **overrides)
        out = Path(self.tmp) / "out"
        render_module.render(plan, out, voice_engine="files",
                             voice_dir=self.voices, crf=30)
        return plan, out

    def test_a_too_short_and_static_video_fails_on_exactly_that(self):
        # The strongest proof that QA is not a rubber stamp: this export is
        # technically perfect but five seconds long, and QA says so. It comes
        # from the plain ffmpeg fallback, whose scenes also sit still too long.
        plan, out = self._render()
        report = qa_module.run(out / "final.mp4", out)
        self.assertEqual(report.status, qa_module.FAIL)
        failed = {check.name for check in report.failures()}
        # No transcriber in the test environment: the voice is not vouched for.
        # The fallback's cards stand under the 62% height floor, and it records
        # no layout to measure the gaps of.
        self.assertEqual(failed, {"duration", "rhythm", "legibility", "layout",
                                  "speech_intelligibility"})
        duration_check = next(c for c in report.checks if c.name == "duration")
        self.assertIn("under", duration_check.detail)

    def test_streams_decode_captions_and_frames_all_pass(self):
        plan, out = self._render()
        report = qa_module.run(out / "final.mp4", out)
        by_name = {check.name: check for check in report.checks}
        for name in ("streams", "decode", "faststart", "captions", "frames",
                     "deliverables", "editorial", "audio_level",
                     "on_screen_text"):
            self.assertEqual(by_name[name].status, qa_module.PASS,
                             "%s: %s" % (name, by_name[name].detail))

    def test_qa_json_is_written_and_machine_readable(self):
        plan, out = self._render()
        qa_module.run(out / "final.mp4", out)
        data = json.loads((out / "qa.json").read_text(encoding="utf-8"))
        self.assertIn(data["status"], (qa_module.PASS, qa_module.REVIEW,
                                       qa_module.FAIL))
        self.assertTrue(data["checks"])
        self.assertIn("ffprobe_available", data)

    def test_frames_are_exported_for_a_human_to_look_at(self):
        plan, out = self._render()
        qa_module.run(out / "final.mp4", out)
        for name in ("hook", "proof", "end"):
            self.assertTrue((out / "qa-frames" / ("%s.png" % name)).is_file())

    def test_a_broken_caption_file_is_caught(self):
        plan, out = self._render()
        (out / "captions.srt").write_text(
            "1\n00:00:00,000 --> 00:00:01,000\nune\ndeux\ntrois\n",
            encoding="utf-8",
        )
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "captions")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("3 lines", check.detail)

    def test_captions_that_are_not_utf8_are_caught(self):
        plan, out = self._render()
        (out / "captions.srt").write_bytes(
            b"1\n00:00:00,000 --> 00:00:01,000\n\xe9chec\n"
        )
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "captions")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("UTF-8", check.detail)

    def test_overlapping_cues_are_caught(self):
        plan, out = self._render()
        cues = [captions.Cue(0.0, 2.0, ["une"]), captions.Cue(1.0, 3.0, ["deux"])]
        captions.write_srt(cues, out / "captions.srt")
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "captions")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("overlaps", check.detail)

    def test_a_missing_deliverable_is_caught(self):
        plan, out = self._render()
        (out / "cover.png").unlink()
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "deliverables")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("cover.png", check.detail)

    def test_a_wrong_sized_video_fails_the_stream_check(self):
        plan, out = self._render()
        wrong = Path(self.tmp) / "wrong.mp4"
        ffmpeg.ffmpeg(["-i", str(out / "final.mp4"), "-vf", "scale=540:960",
                       "-c:v", "libx264", "-pix_fmt", "yuv420p",
                       "-c:a", "copy", str(wrong)])
        report = qa_module.run(wrong, out, write=False)
        check = next(c for c in report.checks if c.name == "streams")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("expected 1080x1920", check.detail)

    def test_a_video_without_audio_fails(self):
        plan, out = self._render()
        mute = Path(self.tmp) / "mute.mp4"
        ffmpeg.ffmpeg(["-i", str(out / "final.mp4"), "-an", "-c:v", "copy", str(mute)])
        report = qa_module.run(mute, out, write=False)
        check = next(c for c in report.checks if c.name == "streams")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("no audio stream", check.detail)

    def test_a_silent_render_with_a_voice_engine_fails_the_level_check(self):
        plan, out = self._render()
        silent = Path(self.tmp) / "silent.mp4"
        ffmpeg.ffmpeg(
            ["-i", str(out / "final.mp4"),
             "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
             "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
             "-shortest", str(silent)]
        )
        report = qa_module.run(silent, out, write=False)
        check = next(c for c in report.checks if c.name == "audio_level")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("silent", check.detail)

    def test_a_silent_render_without_a_voice_engine_is_only_review(self):
        plan = short_plan(self.tmp, self.clip, self.voices,
                          voice={"name": "Jacques", "rate": 180, "engine": "none"})
        out = Path(self.tmp) / "silent-out"
        render_module.render(plan, out, voice_engine="none", crf=30)
        report = qa_module.run(out / "final.mp4", out, write=False)
        levels = {check.name: check.status for check in report.checks}
        self.assertEqual(levels["audio_level"], qa_module.REVIEW)
        self.assertEqual(levels.get("voice"), qa_module.REVIEW)
        self.assertNotEqual(report.status, qa_module.PASS)

    def test_a_late_hook_is_flagged_as_needs_review(self):
        plan, out = self._render()
        data = json.loads((out / "edit-plan.json").read_text(encoding="utf-8"))
        data["hook_end"] = 4.0
        data["proof_start"] = 9.0
        (out / "edit-plan.json").write_text(json.dumps(data), encoding="utf-8")
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "editorial")
        self.assertEqual(check.status, qa_module.REVIEW)
        self.assertIn("hook runs to", check.detail)
        self.assertIn("proof starts at", check.detail)

    def test_missing_evidence_is_flagged(self):
        plan, out = self._render()
        data = json.loads((out / "edit-plan.json").read_text(encoding="utf-8"))
        data["scenes"][1]["evidence"] = ""
        (out / "edit-plan.json").write_text(json.dumps(data), encoding="utf-8")
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "editorial")
        self.assertEqual(check.status, qa_module.REVIEW)
        self.assertIn("no evidence", check.detail)

    def test_a_black_video_fails_the_frame_check(self):
        plan, out = self._render()
        black = Path(self.tmp) / "black.mp4"
        ffmpeg.ffmpeg(
            ["-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=30:d=5",
             "-i", str(out / "final.mp4"), "-map", "0:v", "-map", "1:a",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "copy",
             "-shortest", str(black)]
        )
        report = qa_module.run(black, out, write=False, export_frames=False)
        check = next(c for c in report.checks if c.name == "frames")
        self.assertEqual(check.status, qa_module.FAIL)
        self.assertIn("black", check.detail)

    def test_a_tampered_mask_is_caught(self):
        # Render with a mask, then rewrite the render report so QA looks at an
        # unmasked area: the check must notice the detail.
        clip = self.clip
        plan = short_plan(self.tmp, clip, self.voices)
        plan.scenes[1].masks = []
        out = Path(self.tmp) / "masked"
        plan_raw = short_plan(self.tmp, clip, self.voices).raw
        plan_raw["scenes"][1]["masks"] = [{"x": 100, "y": 100, "w": 200, "h": 80}]
        masked_plan = EditPlan(plan_raw, base_dir=str(self.tmp))
        render_module.render(masked_plan, out, voice_engine="files",
                             voice_dir=self.voices, crf=30)
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "masks")
        self.assertEqual(check.status, qa_module.PASS)

        data = json.loads((out / "render-report.json").read_text(encoding="utf-8"))
        entry = next(item for item in data["geometry"] if item["masks"])
        entry["masks"][0]["y"] = entry["masks"][0]["y"] + 300  # point away from it
        (out / "render-report.json").write_text(json.dumps(data), encoding="utf-8")
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "masks")
        self.assertEqual(check.status, qa_module.FAIL)

    def test_partially_missing_narration_requires_review(self):
        _, out = self._render()
        path = out / "render-report.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["voice"]["spoken_blocks"] = 1
        path.write_text(json.dumps(data), encoding="utf-8")
        report = qa_module.run(out / "final.mp4", out, write=False)
        check = next(c for c in report.checks if c.name == "voice")
        self.assertEqual(check.status, qa_module.REVIEW)


if __name__ == "__main__":
    unittest.main()
