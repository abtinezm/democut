"""ElevenLabs engine: every answer is faked, nothing reaches the network."""
import io
import json
import subprocess
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests.helpers import EnvironmentCase, make_clip, minimal_plan
from democut import cli, elevenlabs, ffmpeg, post, voice
from democut.plan import EditPlan

KEY = "sk_test_secret"


class ElevenLabsTests(EnvironmentCase):
    def setUp(self):
        super().setUp()
        self.set_env(ELEVENLABS_API_KEY=KEY)
        self.sent = []

    def tone(self):
        target = Path(self.tmp) / "tone.mp3"
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", "sine=frequency=220:duration=1", str(target)])
        return target.read_bytes()

    def answering(self, audio):
        def fake(request, timeout):
            self.sent.append(request)
            return io.BytesIO(audio)
        return mock.patch.object(elevenlabs, "_open", side_effect=fake)

    def refusing(self, code, detail):
        def fake(request, timeout):
            self.sent.append(request)
            raise urllib.error.HTTPError(request.full_url, code, "no", {}, io.BytesIO(
                json.dumps({"detail": {"message": detail}}).encode("utf-8")))
        return mock.patch.object(elevenlabs, "_open", side_effect=fake)

    def jobs(self):
        return [{"id": name, "text": text, "voice": "leo",
                 "wav": Path(self.tmp) / (name + ".wav")}
                for name, text in (("a", "Été."), ("b", "Regarde ça !"), ("c", "Fin."))]

    def test_auto_never_picks_it(self):
        self.assertNotEqual(voice.build_engine("auto").name, "elevenlabs")

    def test_request_carries_voice_key_and_neighbours(self):
        with self.answering(self.tone()):
            failed = voice.build_engine("elevenlabs").synthesize_many(
                self.jobs(), 180, Path(self.tmp))
        self.assertEqual(failed, {})
        self.assertEqual(len(self.sent), 3)
        self.assertIn(elevenlabs.VOICES["leo"]["id"], self.sent[1].full_url)
        self.assertEqual(self.sent[1].get_header("Xi-api-key"), KEY)
        body = json.loads(self.sent[1].data.decode("utf-8"))
        self.assertEqual(body, {"text": "Regarde ça !", "model_id": "eleven_multilingual_v2",
                                "previous_text": "Été.", "next_text": "Fin."})
        self.assertGreater(voice.wav_duration(Path(self.tmp) / "b.wav"), 0.5)
        self.assertEqual(list(Path(self.tmp).glob("*.eleven.mp3")), [])

    def test_account_problem_stops_the_run_and_hides_the_key(self):
        with self.refusing(401, "quota exceeded"):
            failed = voice.build_engine("elevenlabs").synthesize_many(
                self.jobs(), 180, Path(self.tmp))
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(set(failed), {"a", "b", "c"})
        self.assertIn("quota exceeded", failed["c"])
        self.assertNotIn(KEY, str(failed))

    def test_one_bad_line_does_not_stop_the_others(self):
        with self.refusing(422, "bad text"):
            voice.build_engine("elevenlabs").synthesize_many(self.jobs(), 180, Path(self.tmp))
        self.assertEqual(len(self.sent), 3)

    def test_redirects_are_not_followed(self):
        self.assertIsNone(elevenlabs._NoRedirect().redirect_request(
            None, None, 302, "Found", {}, "https://example.com"))

    def test_asked_by_name_without_a_key_is_an_error_not_a_silent_video(self):
        self.set_env(ELEVENLABS_API_KEY=None, DEMOCUT_FAKE_OS="linux")
        source = Path(self.tmp) / "fixture.mp4"
        source.touch()
        plan = EditPlan(minimal_plan(source.name), base_dir=self.tmp)
        with self.assertRaises(voice.VoiceUnavailable) as caught:
            voice.synthesize_plan(plan, self.tmp, engine_name="elevenlabs")
        self.assertIn("ELEVENLABS_API_KEY", str(caught.exception))

    def test_keychain_is_read_on_a_mac_only(self):
        self.set_env(ELEVENLABS_API_KEY=None, DEMOCUT_FAKE_OS="darwin")
        answer = subprocess.CompletedProcess([], 0, stdout=b"from-keychain\n")
        with mock.patch.object(elevenlabs.subprocess, "run", return_value=answer) as run:
            self.assertEqual(elevenlabs.api_key(), "from-keychain")
            self.set_env(DEMOCUT_FAKE_OS="linux")
            self.assertIsNone(elevenlabs.api_key())
        self.assertEqual(run.call_count, 1)

    def test_offline_disables_it(self):
        self.set_env(DEMOCUT_OFFLINE="1")
        self.assertFalse(voice.build_engine("elevenlabs").available())

    def test_offline_flag_is_refused_with_it(self):
        source = Path(self.tmp) / "fixture.mp4"
        make_clip(source)
        target = Path(self.tmp) / "plan.json"
        target.write_text(json.dumps(minimal_plan(source.name)), encoding="utf-8")
        errors = io.StringIO()
        with redirect_stdout(errors), redirect_stderr(errors), \
                mock.patch.object(elevenlabs, "_open") as network:
            code = cli.main(["render", str(target), "--out", str(Path(self.tmp) / "out"),
                             "--voice-engine", "elevenlabs", "--offline"])
        self.assertNotEqual(code, 0)
        self.assertIn("--offline", errors.getvalue())
        network.assert_not_called()

    def test_voice_names_and_raw_ids(self):
        engine = voice.build_engine("elevenlabs")
        self.assertEqual(voice.select_voice(engine, "javert", "fr").voice, "leo")
        raw = "A" * 20
        self.assertEqual(voice.select_voice(engine, raw, "fr").voice, raw)

    def test_the_model_is_part_of_the_cache_key(self):
        source = Path(self.tmp) / "fixture.mp4"
        source.touch()
        plan = EditPlan(minimal_plan(source.name), base_dir=self.tmp)
        scene = next(scene for scene in plan.scenes if scene.voice)
        engine = voice.build_engine("elevenlabs")
        first = voice._voice_cache_key(plan, scene, engine, "leo")
        self.set_env(DEMOCUT_ELEVENLABS_MODEL="eleven_v3")
        self.assertNotEqual(first, voice._voice_cache_key(plan, scene, engine, "leo"))

    def test_the_post_says_the_plan_needed_and_the_ai_label(self):
        source = Path(self.tmp) / "fixture.mp4"
        source.touch()
        plan = EditPlan(minimal_plan(source.name), base_dir=self.tmp)
        track = voice.VoiceTrack(voice.select_voice(
            voice.build_engine("elevenlabs"), "leo", "fr"))
        track.available = True
        target = Path(self.tmp) / "post.md"
        post.write(plan, target, [], track=track)
        text = target.read_text(encoding="utf-8")
        self.assertIn(voice.RIGHTS_WARNINGS["elevenlabs"], text)
        self.assertIn("la voix de synthèse sonne vraie", text)
