"""Voice engines: selection, the portable ``files`` engine, and failure modes.

The SAPI engine cannot be executed here -- Windows is not available. What is
tested is its selection logic, its rate mapping and the shape of the PowerShell
script it writes. Running it for real is listed as unverified in STATUS.md.
"""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import (
    EnvironmentCase,
    TempDirCase,
    make_voice_file,
    minimal_plan,
    make_clip,
    requires_ffmpeg,
    requires_tts,
)

from democut import voice as voice_module
from democut.plan import EditPlan


class EngineSelectionTests(EnvironmentCase):
    def setUp(self):
        super().setUp()
        self.set_env(DEMOCUT_VOICE_ENGINE=None)

    def test_auto_is_silent_on_macos(self):
        self.set_env(DEMOCUT_FAKE_OS="darwin")
        self.assertEqual(voice_module.build_engine("auto").name, "none")

    def test_auto_is_silent_on_windows(self):
        self.set_env(DEMOCUT_FAKE_OS="win32")
        self.assertEqual(voice_module.build_engine("auto").name, "none")

    def test_auto_is_silent_on_linux(self):
        self.set_env(DEMOCUT_FAKE_OS="linux")
        self.assertEqual(voice_module.build_engine("auto").name, "none")

    def test_a_voice_directory_wins_over_the_os_default(self):
        self.set_env(DEMOCUT_FAKE_OS="linux")
        engine = voice_module.build_engine("auto", voice_dir=self.tmp)
        self.assertEqual(engine.name, "files")

    def test_environment_override(self):
        self.set_env(DEMOCUT_VOICE_ENGINE="none", DEMOCUT_FAKE_OS="darwin")
        self.assertEqual(voice_module.build_engine("auto").name, "none")

    def test_unknown_engine_is_rejected(self):
        with self.assertRaises(ValueError):
            voice_module.build_engine("robot")

    def test_available_engines_lists_every_one(self):
        names = {entry["engine"] for entry in voice_module.available_engines()}
        self.assertEqual(names, {"pocket", "kyutai-mlx", "say", "sapi",
                                 "recorded", "files", "elevenlabs"})

    def test_unavailable_engines_say_why(self):
        self.set_env(DEMOCUT_FAKE_OS="darwin")
        for entry in voice_module.available_engines():
            if not entry["available"]:
                self.assertTrue(entry["reason"])


class LanguageSafetyTests(EnvironmentCase):
    """BRIEF.md: never swap language silently."""

    class _EnglishOnly(voice_module.VoiceEngine):
        name = "fake"

        def available(self):
            return True

        def list_voices(self, language):
            return []  # nothing for the requested language

        def synthesize(self, *args, **kwargs):
            raise AssertionError("must not be called")

    def test_no_voice_for_the_language_means_silence_not_english(self):
        selection = voice_module.select_voice(self._EnglishOnly(), "Jacques", "fr")
        self.assertIsNone(selection.voice)
        self.assertIn("rather than switching language", selection.note)

    def test_a_substitute_within_the_language_is_reported(self):
        class FrenchOther(self._EnglishOnly):
            name = "say"

            def list_voices(self, language):
                return [{"name": "Thomas", "locale": "fr_FR"}]

        selection = voice_module.select_voice(FrenchOther(), "Jacques", "fr")
        self.assertEqual(selection.voice, "Thomas")
        self.assertIn("not installed", selection.note)

        nobody_chose = voice_module.select_voice(FrenchOther(), "Jacques", "fr", asked=False)
        self.assertEqual((nobody_chose.voice, nobody_chose.note), ("Thomas", None))

    def test_the_requested_voice_is_used_without_a_note(self):
        class Exact(self._EnglishOnly):
            def list_voices(self, language):
                return [{"name": "Jacques", "locale": "fr_FR"}]

        selection = voice_module.select_voice(Exact(), "Jacques", "fr")
        self.assertEqual(selection.voice, "Jacques")
        self.assertIsNone(selection.note)


class SapiTests(unittest.TestCase):
    """Simulated: the script and the rate mapping, never a real SAPI call."""

    def test_rate_mapping_is_centred_on_180_wpm(self):
        self.assertEqual(voice_module.words_per_minute_to_sapi_rate(180), 0)
        self.assertEqual(voice_module.words_per_minute_to_sapi_rate(200), 1)
        self.assertEqual(voice_module.words_per_minute_to_sapi_rate(140), -2)

    def test_rate_is_clamped_to_the_sapi_range(self):
        self.assertEqual(voice_module.words_per_minute_to_sapi_rate(10000), 10)
        self.assertEqual(voice_module.words_per_minute_to_sapi_rate(-10000), -10)

    def test_script_reads_the_text_from_a_utf8_file(self):
        script = voice_module.SAPI_SCRIPT
        self.assertIn("System.Speech", script)
        self.assertIn("ReadAllText($TextPath, [System.Text.Encoding]::UTF8)", script)
        self.assertIn("SetOutputToWaveFile($OutPath)", script)

    def test_script_takes_everything_as_parameters(self):
        # Nothing may be interpolated into the command line.
        for parameter in ("$TextPath", "$OutPath", "$VoiceName", "$Rate"):
            self.assertIn(parameter, voice_module.SAPI_SCRIPT)

    def test_hostile_text_is_only_passed_by_utf8_file(self):
        import tempfile

        text = "Élodie d'été; $(Write-Output 'hostile') & <xml>"
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "démo d'été"
            work.mkdir()
            with mock.patch.object(voice_module.plat, "find_binary", return_value="powershell.exe"), \
                    mock.patch.object(voice_module.plat, "is_windows", return_value=True):
                engine = voice_module.SapiEngine()

            def invoke(folder, args):
                self.assertNotIn(text, args)
                path = Path(args[args.index("-TextPath") + 1])
                self.assertEqual(path.read_bytes().decode("utf-8"), text)
                Path(args[args.index("-OutPath") + 1]).write_bytes(b"mock WAV")
                return 0, "", ""

            with mock.patch.object(engine, "available", return_value=True), \
                    mock.patch.object(engine, "_invoke", side_effect=invoke), \
                    mock.patch.object(voice_module, "_normalise_to_wav") as normalise:
                engine.synthesize(text, work / "voix.wav", "Microsoft Hortense", 180, work)
                normalise.assert_called_once()

    def test_script_is_written_with_a_bom_and_crlf(self):
        import tempfile

        engine = voice_module.SapiEngine()
        with tempfile.TemporaryDirectory() as tmp:
            path = engine._script(Path(tmp))
            raw = path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", raw)


@requires_ffmpeg
class FilesEngineTests(TempDirCase):
    """The portable engine: real narration files, no TTS anywhere."""

    def setUp(self):
        super().setUp()
        self.voices = Path(self.tmp) / "voices"
        self.voices.mkdir()

    def test_finds_a_file_per_scene_id(self):
        make_voice_file(self.voices / "hook.wav", 1.2)
        engine = voice_module.FilesEngine(self.voices)
        self.assertTrue(engine.available())
        self.assertIsNotNone(engine.find("hook"))
        self.assertIsNone(engine.find("missing"))

    def test_synthesize_normalises_to_48k_mono(self):
        make_voice_file(self.voices / "hook.wav", 1.2)
        engine = voice_module.FilesEngine(self.voices)
        out = Path(self.tmp) / "out.wav"
        engine.synthesize("ignored", out, "hook", 180, Path(self.tmp))
        import wave

        with wave.open(str(out), "rb") as handle:
            self.assertEqual(handle.getframerate(), 48000)
            self.assertEqual(handle.getnchannels(), 1)
        self.assertGreater(voice_module.wav_duration(out), 0.5)

    def test_a_missing_file_raises_voice_unavailable(self):
        engine = voice_module.FilesEngine(self.voices)
        with self.assertRaises(voice_module.VoiceUnavailable):
            engine.synthesize("x", Path(self.tmp) / "o.wav", "absent", 180,
                              Path(self.tmp))

    def test_a_missing_directory_is_unavailable_with_a_reason(self):
        engine = voice_module.FilesEngine(Path(self.tmp) / "nowhere")
        self.assertFalse(engine.available())
        self.assertIn("not found", engine.why_unavailable())


@requires_ffmpeg
class SynthesizePlanTests(TempDirCase):
    def _plan(self, **voice):
        clip = make_clip(self.path("clip.mp4"), duration=3.0)
        raw = minimal_plan(clip)
        raw["voice"] = dict({"name": "Jacques", "rate": 180}, **voice)
        return EditPlan(raw, base_dir=self.tmp)

    def test_missing_engine_falls_back_to_estimated_timings(self):
        plan = self._plan(engine="none")
        track = voice_module.synthesize_plan(plan, Path(self.tmp) / "v",
                                             engine_name="none")
        self.assertFalse(track.available)
        self.assertTrue(track.warnings)
        self.assertEqual(len(track.blocks), 3)
        for block in track.blocks:
            self.assertIsNone(block["wav"])
            self.assertGreater(block["duration"], 0.5)

    def test_files_engine_drives_the_timeline(self):
        voices = Path(self.tmp) / "voices"
        voices.mkdir()
        for scene_id, length in (("hook", 1.0), ("proof", 2.0), ("cta", 1.5)):
            make_voice_file(voices / ("%s.wav" % scene_id), length)
        plan = self._plan(engine="files")
        track = voice_module.synthesize_plan(
            plan, Path(self.tmp) / "v", engine_name="files", voice_dir=voices
        )
        self.assertTrue(track.available)
        self.assertEqual(track.spoken_blocks, 3)
        self.assertAlmostEqual(track.by_scene("proof")["duration"], 2.0, delta=0.2)

    def test_a_partially_missing_voice_directory_is_reported(self):
        voices = Path(self.tmp) / "voices"
        voices.mkdir()
        make_voice_file(voices / "hook.wav", 1.0)
        plan = self._plan(engine="files")
        track = voice_module.synthesize_plan(
            plan, Path(self.tmp) / "v", engine_name="files", voice_dir=voices
        )
        self.assertEqual(track.spoken_blocks, 1)
        self.assertTrue(any("proof" in warning for warning in track.warnings))

    @requires_tts
    def test_real_engine_produces_measurable_audio(self):
        plan = self._plan()
        track = voice_module.synthesize_plan(plan, Path(self.tmp) / "v")
        self.assertTrue(track.available)
        self.assertEqual(track.spoken_blocks, 3)
        for block in track.blocks:
            self.assertGreater(block["duration"], 0.4)
            self.assertTrue(Path(block["wav"]).is_file())

    @requires_tts
    def test_text_with_accents_and_quotes_is_spoken(self):
        clip = make_clip(self.path("clip2.mp4"), duration=3.0)
        raw = minimal_plan(clip)
        raw["scenes"][0]["voice"] = "À l'écran : ça marche, 100 % — vraiment."
        plan = EditPlan(raw, base_dir=self.tmp)
        track = voice_module.synthesize_plan(plan, Path(self.tmp) / "v2")
        self.assertIsNotNone(track.by_scene("hook")["wav"])


class EstimateTests(unittest.TestCase):
    def test_estimate_grows_with_the_text(self):
        short = voice_module.estimate_duration("Trois mots ici")
        longer = voice_module.estimate_duration("Trois mots ici " * 10)
        self.assertGreater(longer, short)

    def test_estimate_has_a_floor(self):
        self.assertGreaterEqual(voice_module.estimate_duration("Oui"), 1.0)


if __name__ == "__main__":
    unittest.main()
