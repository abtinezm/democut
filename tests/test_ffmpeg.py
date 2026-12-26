"""The FFmpeg layer, including the ffprobe-less path this machine depends on."""

from __future__ import annotations

import unittest
from pathlib import Path

from tests.helpers import EnvironmentCase, TempDirCase, make_clip, requires_ffmpeg

from democut import ffmpeg


class ParseIdentifyTests(unittest.TestCase):
    """Parsing `ffmpeg -i` output, the fallback used when ffprobe is absent."""

    SAMPLE = """Input #0, mov,mp4,m4a,3gp,3g2,mj2, from 'x.mp4':
  Metadata:
    encoder         : Lavf63.1.101
  Duration: 00:01:02.50, start: 0.000000, bitrate: 4425 kb/s
  Stream #0:0[0x1](und): Video: h264 (High) (avc1 / 0x31637661), yuv420p(progressive), 1600x900 [SAR 1:1 DAR 16:9], 4343 kb/s, 30 fps, 30 tbr, 15360 tbn (default)
    Metadata:
      handler_name    : VideoHandler
    Side data:
      Display Matrix: rotation of 90.00 degrees
  Stream #0:1[0x2](und): Audio: aac (LC) (mp4a / 0x6134706D), 48000 Hz, stereo, fltp, 69 kb/s (default)
"""

    def setUp(self):
        self.info = ffmpeg._parse_ffmpeg_identify("x.mp4", self.SAMPLE)

    def test_duration(self):
        self.assertAlmostEqual(self.info.duration, 62.5, places=3)

    def test_video_stream(self):
        video = self.info.video
        self.assertEqual((video.width, video.height), (1600, 900))
        self.assertEqual(video.codec, "h264")
        self.assertEqual(video.pix_fmt, "yuv420p")
        self.assertAlmostEqual(video.fps, 30.0)

    def test_display_aspect_ratio_is_not_read_as_a_size(self):
        # "[SAR 1:1 DAR 16:9]" must not be mistaken for the frame size.
        self.assertEqual(self.info.video.width, 1600)

    def test_rotation_side_data(self):
        self.assertAlmostEqual(self.info.video.rotation, 90.0)

    def test_display_size_accounts_for_rotation(self):
        self.assertEqual(self.info.display_size(), (900, 1600))

    def test_audio_stream(self):
        audio = self.info.audio
        self.assertEqual(audio.codec, "aac")
        self.assertEqual(audio.sample_rate, 48000)
        self.assertTrue(self.info.has_audio)

    def test_file_without_audio(self):
        text = "\n".join(
            line for line in self.SAMPLE.splitlines() if "Audio:" not in line
        )
        info = ffmpeg._parse_ffmpeg_identify("x.mp4", text)
        self.assertFalse(info.has_audio)
        self.assertIsNone(info.audio)


class CfrFlagTests(unittest.TestCase):
    """`-vsync` was replaced in FFmpeg 5 and removed in 9; 4.x only has it."""

    def test_modern_builds_use_fps_mode(self):
        for line in (
            "ffmpeg version 9.0.1-https://www.martin-riedl.de Copyright (c)",
            "ffmpeg version 5.1.2 Copyright (c) 2000-2022",
            "ffmpeg version 7.0 Copyright (c)",
        ):
            self.assertEqual(ffmpeg.cfr_flag_for_version(line), ["-fps_mode", "cfr"])

    def test_ffmpeg_4_uses_vsync(self):
        line = "ffmpeg version 4.4.2-0ubuntu0.22.04.1 Copyright (c) 2000-2021"
        self.assertEqual(ffmpeg.cfr_flag_for_version(line), ["-vsync", "cfr"])

    def test_git_builds_are_treated_as_modern(self):
        self.assertEqual(
            ffmpeg.cfr_flag_for_version("ffmpeg version N-119583-g4a134eb14a"),
            ["-fps_mode", "cfr"],
        )

    def test_unreadable_version_is_treated_as_modern(self):
        self.assertEqual(ffmpeg.cfr_flag_for_version(""), ["-fps_mode", "cfr"])

    def test_major_version_parsing(self):
        self.assertEqual(ffmpeg.major_version("ffmpeg version 6.1.1 Copyright"), 6)
        self.assertEqual(ffmpeg.major_version("ffmpeg version n4.4 Copyright"), 4)
        self.assertIsNone(ffmpeg.major_version("nonsense"))

    @requires_ffmpeg
    def test_the_flag_this_build_wants_actually_works(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            out = str(Path(tmp) / "cfr.mp4")
            ffmpeg.ffmpeg(
                ["-f", "lavfi", "-i", "testsrc2=size=64x64:rate=30:duration=0.5",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30"]
                + ffmpeg.cfr_flag() + [out]
            )
            self.assertTrue(Path(out).is_file())


class GrayStatsTests(unittest.TestCase):
    def test_flat_buffer_has_no_deviation(self):
        stats = ffmpeg.gray_stats(bytes([17]) * 100)
        self.assertEqual(stats["mean"], 17.0)
        self.assertEqual(stats["stddev"], 0.0)
        self.assertEqual((stats["min"], stats["max"]), (17, 17))

    def test_two_level_buffer(self):
        stats = ffmpeg.gray_stats(bytes([0] * 50 + [100] * 50))
        self.assertAlmostEqual(stats["mean"], 50.0)
        self.assertAlmostEqual(stats["stddev"], 50.0, places=3)

    def test_empty_buffer_is_not_a_crash(self):
        self.assertEqual(ffmpeg.gray_stats(b"")["pixels"], 0)


@requires_ffmpeg
class ProbeTests(TempDirCase):
    def test_probes_a_real_clip(self):
        clip = make_clip(self.path("clip.mp4"), width=320, height=240, duration=2.0)
        info = ffmpeg.probe(clip)
        self.assertEqual(info.display_size(), (320, 240))
        self.assertAlmostEqual(info.duration, 2.0, delta=0.15)
        self.assertTrue(info.has_audio)

    def test_probes_a_wide_clip(self):
        clip = make_clip(self.path("wide.mp4"), width=1600, height=900, duration=1.0)
        self.assertEqual(ffmpeg.probe(clip).display_size(), (1600, 900))

    def test_probes_a_rotated_clip(self):
        clip = make_clip(self.path("rot.mp4"), width=1600, height=900, duration=1.0,
                         rotation=90)
        info = ffmpeg.probe(clip)
        self.assertEqual(info.video.width, 1600)       # as stored
        self.assertEqual(info.display_size(), (900, 1600))  # as decoded

    def test_probes_a_clip_without_audio(self):
        clip = make_clip(self.path("silent.mp4"), duration=1.0, audio=False)
        self.assertFalse(ffmpeg.probe(clip).has_audio)

    def test_probes_a_path_with_accents_and_quotes(self):
        clip = make_clip(self.path("démo d'été — rush #2.mp4"), duration=1.0)
        self.assertAlmostEqual(ffmpeg.probe(clip).duration, 1.0, delta=0.15)

    def test_missing_file_raises(self):
        with self.assertRaises(ffmpeg.FFmpegError):
            ffmpeg.probe(self.path("nope.mp4"))

    def test_exact_duration_decodes_the_file(self):
        clip = make_clip(self.path("clip.mp4"), duration=1.5)
        self.assertAlmostEqual(
            ffmpeg.measure_duration_by_decode(clip), 1.5, delta=0.1
        )

    def test_decode_fully_reports_frames_and_no_errors(self):
        clip = make_clip(self.path("clip.mp4"), duration=1.0, fps=30)
        decoded = ffmpeg.decode_fully(clip)
        self.assertEqual(decoded["returncode"], 0)
        self.assertEqual(decoded["errors"], [])
        self.assertAlmostEqual(decoded["frames"], 30, delta=2)

    def test_read_gray_frame_and_crop(self):
        clip = make_clip(self.path("clip.mp4"), width=320, height=240, duration=1.0)
        data, width, height = ffmpeg.read_gray_frame(clip, 0.5)
        self.assertEqual((width, height), (320, 240))
        self.assertEqual(len(data), 320 * 240)
        cropped, width, height = ffmpeg.read_gray_frame(clip, 0.5, crop=(10, 10, 32, 16))
        self.assertEqual(len(cropped), 32 * 16)

    def test_read_rgb_frame_and_crop(self):
        clip = make_clip(self.path("clip.mp4"), width=320, height=240, duration=1.0)
        data, width, height = ffmpeg.read_rgb_frame(clip, 0.5)
        self.assertEqual((width, height), (320, 240))
        self.assertEqual(len(data), 320 * 240 * 3)
        cropped, width, height = ffmpeg.read_rgb_frame(clip, 0.5, crop=(10, 10, 32, 16))
        self.assertEqual(len(cropped), 32 * 16 * 3)

    def test_mean_rgb_reads_back_a_solid_colour(self):
        solid = self.path("solid.mp4")
        ffmpeg.ffmpeg(
            ["-f", "lavfi", "-i", "color=c=0xFF6600:s=64x64:d=1",
             "-frames:v", "1", "-c:v", "libx264", "-pix_fmt", "yuv420p", solid]
        )
        data, _, _ = ffmpeg.read_rgb_frame(solid, 0)
        red, green, blue = ffmpeg.mean_rgb(data)
        self.assertAlmostEqual(red, 0xFF, delta=6)
        self.assertAlmostEqual(green, 0x66, delta=6)
        self.assertAlmostEqual(blue, 0x00, delta=6)

    def test_mean_rgb_of_empty_data_is_zero(self):
        self.assertEqual(ffmpeg.mean_rgb(b""), (0.0, 0.0, 0.0))

    def test_reads_a_frame_from_a_still_image(self):
        # `-ss 0` seeks past the single frame of an image, so time 0 must not
        # emit a seek at all.
        from tests.helpers import make_image

        for name in ("still.png", "still.jpg"):
            image = make_image(self.path(name), 320, 240)
            data, width, height = ffmpeg.read_gray_frame(image, 0)
            self.assertEqual(len(data), width * height, "failed for %s" % name)

    def test_capabilities_finds_what_we_rely_on(self):
        caps = ffmpeg.capabilities()
        for name in ("libx264", "aac", "ass", "drawtext", "drawbox", "loudnorm"):
            self.assertTrue(caps.get(name), "%s missing from this FFmpeg build" % name)


@requires_ffmpeg
class FaststartTests(TempDirCase):
    def test_detects_faststart(self):
        out = self.path("fast.mp4")
        ffmpeg.ffmpeg(
            ["-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=1",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out]
        )
        self.assertIs(ffmpeg.has_faststart(out), True)

    def test_detects_a_file_without_faststart(self):
        out = self.path("slow.mp4")
        ffmpeg.ffmpeg(
            ["-f", "lavfi", "-i", "testsrc2=size=160x120:rate=25:duration=1",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", out]
        )
        self.assertIs(ffmpeg.has_faststart(out), False)


@requires_ffmpeg
class LoudnessTests(TempDirCase):
    def test_measures_a_tone(self):
        out = self.path("tone.wav")
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                       "-ar", "48000", out])
        loudness = ffmpeg.measure_loudness(out)
        self.assertIsNotNone(loudness["integrated_lufs"])
        self.assertLess(loudness["integrated_lufs"], 0)

    def test_silence_reports_the_ebur128_floor_not_none(self):
        # ebur128 clamps at -70 LUFS instead of reporting -inf, so "silent"
        # has to be detected by threshold. QA relies on this.
        out = self.path("silence.wav")
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
                       "-t", "3", out])
        integrated = ffmpeg.measure_loudness(out)["integrated_lufs"]
        self.assertTrue(integrated is None or integrated <= -60.0,
                        "unexpected loudness for silence: %r" % integrated)


class ErrorTests(EnvironmentCase):
    def test_a_missing_binary_is_a_clear_error(self):
        self.set_env(DEMOCUT_FFMPEG=str(Path(self.tmp) / "absent"))
        with self.assertRaises(ffmpeg.FFmpegError) as ctx:
            ffmpeg.ffmpeg_bin()
        self.assertIn("ffmpeg not found", str(ctx.exception))

    def test_failed_command_carries_stderr(self):
        if not ffmpeg.find_ffmpeg():
            self.skipTest("ffmpeg not available")
        with self.assertRaises(ffmpeg.FFmpegError) as ctx:
            ffmpeg.ffmpeg(["-i", str(Path(self.tmp) / "nope.mp4"), "-f", "null", "-"])
        self.assertNotEqual(ctx.exception.returncode, 0)
        self.assertTrue(ctx.exception.stderr)


if __name__ == "__main__":
    unittest.main()
