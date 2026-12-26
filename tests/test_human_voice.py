"""Phase 11: neural voices, recorded voices, and what checks them.

Nothing here downloads or runs a model. The workers are replaced by a function
that answers what a worker would, and Windows is simulated.
"""

from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

from tests.helpers import (EnvironmentCase, TempDirCase, make_clip, make_voice_file,
                           minimal_plan, requires_ffmpeg)

from democut import (captions, cli, ffmpeg, neural, plan as plan_module, post, qa,
                     recorded, speech, venvs)
from democut import platform_support as plat
from democut import voice as voice_module


def words(text, start=0.0, each=0.3):
    """What whisper answers: timed words."""
    return [{"text": word, "start": round(start + index * each, 3),
             "end": round(start + (index + 1) * each, 3)}
            for index, word in enumerate(text.split())]


def fake_worker(spoken=1.0):
    """A pocket worker that hums instead of speaking."""
    calls = []

    def run(name, job, work_dir, timeout=1800, online=False):
        calls.append((name, job, online))
        for block in job.get("blocks", []):
            make_voice_file(block["wav"], spoken)
        return {"files": []}
    run.calls = calls
    return run


def make_plan(folder, **overrides):
    clip = Path(folder) / "x.mp4"
    if not clip.is_file():
        make_clip(clip, 320, 180, 2.0, audio=False)
    return plan_module.EditPlan(minimal_plan("x.mp4", **overrides), base_dir=str(folder))


def installed(name, os_name=None):
    return "python" if name == "pocket" else None


class VenvTests(EnvironmentCase):
    def test_interpreter_layout_follows_the_os(self):
        self.assertEqual(
            venvs.interpreter_in(r"C:\Users\Zoé\démo cut\.democut\venvs\pocket", "win32"),
            PureWindowsPath(r"C:\Users\Zoé\démo cut\.democut\venvs\pocket\Scripts\python.exe"))
        self.assertEqual(str(venvs.interpreter_in("/x/pocket", "linux")), "/x/pocket/bin/python")

    def test_a_windows_environment_is_found_on_disk(self):
        self.set_env(DEMOCUT_HOME=self.tmp, DEMOCUT_POCKET_PYTHON=None)
        root = Path(self.tmp) / "venvs" / "pocket"
        (root / "Lib" / "site-packages" / "pocket_tts").mkdir(parents=True)
        (root / "Scripts").mkdir()
        python = root / "Scripts" / "python.exe"
        python.write_bytes(b"")
        # The simulated path uses backslashes, which only Windows can open.
        with patch.object(venvs, "interpreter_in", return_value=python):
            self.assertEqual(venvs.python_for("pocket", "win32"), str(python))

    def test_an_empty_override_switches_an_engine_off(self):
        self.set_env(DEMOCUT_POCKET_PYTHON="")
        self.assertIsNone(venvs.python_for("pocket"))
        self.assertIn("DEMOCUT_POCKET_PYTHON", venvs.why_missing("pocket"))

    def test_kyutai_is_macos_only(self):
        self.assertIsNone(venvs.python_for("kyutai-mlx", "win32"))
        self.assertIn("macOS", venvs.why_missing("kyutai-mlx", "win32"))

    def test_windows_asks_the_py_launcher_for_a_version(self):
        def find(name, env, os_name=None):
            return r"C:\Windows\py.exe" if name == "py" else None
        with patch.object(plat, "find_binary", side_effect=find):
            commands = venvs.python_candidates("pocket", "win32")
        self.assertIn([r"C:\Windows\py.exe", "-3.12"], commands)

    def test_a_missing_package_names_the_command_that_installs_it(self):
        self.set_env(DEMOCUT_HOME=self.tmp, DEMOCUT_POCKET_PYTHON=None)
        with patch.object(venvs, "_has_module", return_value=False):
            with self.assertRaises(venvs.VenvError) as caught:
                venvs.run_worker("pocket", {}, self.tmp)
        self.assertIn("voices install pocket", str(caught.exception))

    def test_a_worker_is_offline_unless_installing(self):
        def answer(args, **_):
            job = json.loads(Path(args[2]).read_text(encoding="utf-8"))
            Path(args[3]).write_text(json.dumps({"online": job["online"], "text": job["t"]}),
                                     encoding="utf-8")
            return 0, "", ""
        with patch.object(venvs, "python_for", return_value="python"), \
                patch.object(ffmpeg, "run", side_effect=answer):
            told = venvs.run_worker("pocket", {"t": "Été ; $(rm)"}, self.tmp)
        self.assertEqual(told, {"online": False, "text": "Été ; $(rm)"})


class EngineChoiceTests(EnvironmentCase):
    def test_pocket_is_the_default_once_installed_on_every_os(self):
        for name in ("darwin", "win32", "linux"):
            self.set_env(DEMOCUT_FAKE_OS=name)
            with self.subTest(os=name), patch.object(venvs, "python_for", side_effect=installed):
                self.assertEqual(voice_module.build_engine("auto").name, "pocket")

    def test_silence_is_the_fallback(self):
        for name, engine in (("darwin", "none"), ("win32", "none"), ("linux", "none")):
            self.set_env(DEMOCUT_FAKE_OS=name)
            self.assertEqual(voice_module.build_engine("auto").name, engine)

    def test_a_language_pocket_does_not_speak_stays_silent(self):
        self.set_env(DEMOCUT_FAKE_OS="darwin")
        with patch.object(venvs, "python_for", side_effect=installed):
            self.assertEqual(voice_module.build_engine("auto", language="it").name, "none")

    def test_a_recording_wins(self):
        with patch.object(venvs, "python_for", side_effect=installed):
            self.assertEqual(voice_module.build_engine("auto", voice_file="x.m4a").name,
                             "recorded")

    @requires_ffmpeg
    def test_a_recording_that_is_not_there_is_an_error_not_a_silent_video(self):
        plan = make_plan(self.tmp)
        with self.assertRaises(voice_module.VoiceUnavailable):
            voice_module.synthesize_plan(plan, self.tmp, "recorded")


class CatalogueTests(EnvironmentCase):
    def select(self, voice, engine="pocket", language="fr"):
        with patch.object(venvs, "python_for", return_value="python"):
            return voice_module.select_voice(voice_module.build_engine(engine), voice, language)

    def test_every_voice_may_be_used_commercially(self):
        for engine, voices in neural.CATALOGUE.items():
            for voice in voices:
                self.assertIn(voice["licence"], (neural.CC0, neural.CC_BY), voice["name"])
                self.assertNotIn("expresso", voice["path"])

    def test_javert_carries_the_model_credit(self):
        chosen = self.select("javert")
        self.assertEqual(chosen.voice, "javert")
        self.assertEqual(chosen.credit, "Kyutai Pocket TTS, CC BY 4.0")

    def test_a_non_commercial_voice_is_refused(self):
        with self.assertRaises(voice_module.VoiceUnavailable):
            self.select("cosette")

    def test_an_os_voice_name_is_replaced_and_said(self):
        chosen = self.select("Jacques")
        self.assertEqual(chosen.voice, "javert")
        self.assertIn("Jacques", chosen.note)

    def test_cloning_is_off_until_the_user_turns_it_on(self):
        sample = Path(self.tmp) / "moi.wav"
        sample.write_bytes(b"RIFF")
        self.set_env(DEMOCUT_VOICE_CLONING=None)
        with self.assertRaises(voice_module.VoiceUnavailable) as caught:
            self.select(str(sample))
        self.assertIn("DEMOCUT_VOICE_CLONING", str(caught.exception))
        self.set_env(DEMOCUT_VOICE_CLONING="1")
        self.assertEqual(self.select(str(sample)).voice, str(sample))
        with self.assertRaises(voice_module.VoiceUnavailable):
            self.select(str(sample), engine="kyutai-mlx")

    def test_the_pace_stays_in_the_range_that_keeps_a_voice_natural(self):
        self.assertTrue(1.05 <= neural.DEFAULT_SPEED <= 1.12)
        self.assertIn("atempo=1.080", neural.polish_chain(neural.DEFAULT_SPEED))


@requires_ffmpeg
class SynthesisTests(EnvironmentCase):
    def plan(self, **overrides):
        return make_plan(self.tmp, voice={"name": "javert"}, **overrides)

    def test_one_worker_run_speaks_the_whole_plan(self):
        worker = fake_worker()
        with patch.object(venvs, "python_for", side_effect=installed), \
                patch.object(venvs, "run_worker", side_effect=worker):
            track = voice_module.synthesize_plan(self.plan(), self.tmp, "pocket")
        self.assertEqual(len(worker.calls), 1)
        name, job, online = worker.calls[0]
        self.assertEqual((name, job["language"], job["voice"], online),
                         ("pocket", "french", "javert", False))
        self.assertEqual(track.spoken_blocks, 3)
        # Played 8% faster, and the file really is shorter.
        self.assertAlmostEqual(track.blocks[0]["duration"], 1.0 / 1.08, delta=0.08)

    def test_a_worker_that_fails_renders_silent_and_says_so(self):
        with patch.object(venvs, "python_for", side_effect=installed), \
                patch.object(venvs, "run_worker", side_effect=venvs.VenvError("boom")):
            track = voice_module.synthesize_plan(self.plan(), self.tmp, "pocket")
        self.assertFalse(track.available)
        self.assertIn("boom", " ".join(track.warnings))

    def test_the_cache_key_holds_text_voice_and_engine(self):
        plan = self.plan()
        scene = plan.scenes[0]
        pocket, kyutai = neural.PocketEngine(), neural.KyutaiEngine()

        def key(engine, voice):
            return voice_module._voice_cache_key(plan, scene, engine, voice)
        first = key(pocket, "javert")
        self.assertEqual(first, key(neural.PocketEngine(), "javert"))
        self.assertNotEqual(first, key(pocket, "marius"))
        self.assertNotEqual(first, key(kyutai, "javert"))
        pocket.speed = 1.12
        self.assertNotEqual(first, key(pocket, "javert"))
        scene.voice += " Encore."
        self.assertNotEqual(first, key(neural.PocketEngine(), "javert"))


class WordTests(unittest.TestCase):
    def test_numbers_and_accents_compare_as_they_sound(self):
        self.assertEqual(speech.word_error_rate("Soixante-deux pour cent, à peine",
                                                "62 % a peine"), 0.0)

    def test_one_word_in_four(self):
        self.assertEqual(speech.word_error_rate("on lit tout ici", "on lit rien ici"), 0.25)
        self.assertEqual(speech.word_error_rate("on lit tout ici", ""), 1.0)

    def test_misheard_words_are_named(self):
        self.assertEqual(speech.misheard(["copie", "ta", "sortie"], ["colt", "ta", "sortie"]),
                         [0])
        self.assertEqual(speech.misheard(["demo", "cut"], ["democut"]), [])

    def test_alignment_places_what_was_not_heard_between_its_neighbours(self):
        timed, share = speech.align(["Une", "commande", "suffit"],
                                    [{"text": "Une", "start": 0.1, "end": 0.3},
                                     {"text": "suffit", "start": 1.0, "end": 1.4}], 1.5)
        self.assertAlmostEqual(share, 2 / 3.0)
        self.assertFalse(timed[1]["heard"])
        self.assertTrue(0.3 <= timed[1]["start"] < timed[1]["end"] <= 1.0)

    def test_spans_cut_in_the_silence_between_two_lines(self):
        heard = words("Voici la promesse") + words("Et voici la preuve", start=2.0)
        cuts = speech.spans([("a", ["Voici", "la", "promesse."]),
                             ("b", ["Et", "voici", "la", "preuve."]),
                             ("c", ["Jamais", "dit", "ici"])], heard, 4.0)
        self.assertTrue(0.9 <= cuts["a"][1] <= cuts["b"][0] <= 2.0)
        self.assertIsNone(cuts["c"])


@requires_ffmpeg
class RecordedTests(EnvironmentCase):
    def plan(self):
        return make_plan(self.tmp)

    def test_one_file_per_scene_needs_nothing_installed(self):
        for name in ("hook", "proof", "cta"):
            make_voice_file(Path(self.tmp) / (name + ".wav"), 1.2)
        track = voice_module.synthesize_plan(self.plan(), Path(self.tmp) / "work", "recorded",
                                             voice_dir=self.tmp)
        self.assertEqual(track.spoken_blocks, 3)
        self.assertIsNone(track.selection.credit)

    def test_one_take_needs_the_transcriber_and_says_which(self):
        take = make_voice_file(Path(self.tmp) / "take.wav", 3.0)
        engine = recorded.RecordedEngine(take)
        with self.assertRaises(voice_module.VoiceUnavailable) as caught:
            engine.synthesize_many([{"id": "a", "text": "Bonjour", "wav": "a.wav"}], 180,
                                   self.tmp)
        self.assertIn("voices install whisper", str(caught.exception))

    def test_one_take_is_cut_and_the_captions_follow_it(self):
        plan = self.plan()
        take = Path(self.tmp) / "take.wav"
        # Three hums a second apart stand in for three lines read in order.
        ffmpeg.ffmpeg(["-f", "lavfi", "-i",
                       "aevalsrc='0.3*sin(2*PI*220*t)*lt(mod(t,3),2)':d=9:s=48000",
                       "-ac", "1", str(take)])
        before = take.read_bytes()
        plan.voice_file = take
        script = [scene.voice for scene in plan.scenes]

        def transcribe(files, language, work_dir, cache=None):
            if len(files) == 1:      # the cleaned take: pauses are capped
                step = voice_module.wav_duration(files[0]) / 3.0
                return [[word for index, line in enumerate(script)
                         for word in words(line, index * step + 0.05,
                                           1.8 / len(line.split()))]]
            return [words(line, 0.1, 1.7 / len(line.split())) for line in script]
        with patch.object(speech, "available", return_value=True), \
                patch.object(speech, "transcribe", side_effect=transcribe):
            track = voice_module.synthesize_plan(plan, Path(self.tmp) / "work", "recorded")
        self.assertEqual(track.spoken_blocks, 3, track.warnings)
        for block, scene in zip(track.blocks, plan.scenes):
            self.assertTrue(1.5 < block["duration"] < 2.6, block["duration"])
            self.assertEqual(scene.voice_duration, block["duration"])
            self.assertEqual(len(block["words"]), len(captions.pop_tokens(block["text"])))
        self.assertIn("measured", track.word_timings())
        self.assertEqual(take.read_bytes(), before, "the recording was modified")

    def test_cleaning_trims_silence_and_evens_the_level(self):
        source, target = Path(self.tmp) / "raw.wav", Path(self.tmp) / "clean.wav"
        ffmpeg.ffmpeg(["-f", "lavfi", "-i",
                       "aevalsrc='0.02*sin(2*PI*220*t)*between(t,1.5,3.5)':d=6:s=44100",
                       str(source)])
        recorded.clean(source, target)
        self.assertLess(voice_module.wav_duration(target), 2.6)

    def test_a_noisy_room_still_counts_as_silence(self):
        source, target = Path(self.tmp) / "raw.wav", Path(self.tmp) / "clean.wav"
        ffmpeg.ffmpeg(["-f", "lavfi", "-i",
                       "aevalsrc='0.4*sin(2*PI*220*t)*between(t,2,4)"
                       "+0.006*(2*random(0)-1)':d=6:s=48000", str(source)])
        level = recorded.clean(source, target)
        self.assertTrue(recorded.QUIETEST_DB <= level <= recorded.LOUDEST_DB, level)
        self.assertLess(voice_module.wav_duration(target), 2.7)

    def test_a_model_click_is_dropped_before_the_silence_after_it(self):
        self.assertIn("atrim=start=0.030",
                      neural.polish_chain(1.08, neural.KyutaiEngine.skip))
        self.assertIn("atrim=start=0.000",
                      neural.polish_chain(1.08, neural.PocketEngine.skip))

    def test_the_teleprompter_gives_each_line_its_time(self):
        plan = self.plan()
        plan.scenes[0].max_duration, plan.scenes[0].tail = 1.0, 0.1
        text = recorded.teleprompter(plan)
        for scene in plan.scenes:
            self.assertIn("> " + scene.voice, text)
            self.assertIn("`%s.m4a`" % scene.id, text)
        self.assertIn("0.9 s at most", text)
        self.assertIn("--voice-file", text)


@requires_ffmpeg
class PlacementTests(TempDirCase):
    def scenes(self, lengths, overlap):
        plan = make_plan(self.tmp)
        for scene, length in zip(plan.scenes, lengths):
            scene.voice_duration, scene.min_duration = length, 0.5
            scene.content_duration = lambda: 0.0
        overlaps = [overlap] * (len(plan.scenes) - 1)
        plan_module.resolve_timeline(plan, 30, overlaps)
        for _ in plan.scenes:
            if not plan_module.place_voices(plan, 0.04):
                break
            plan_module.resolve_timeline(plan, 30, overlaps)
        return plan

    def test_voices_never_overlap_and_never_leave_a_hole(self):
        for overlap in (0.0, 0.27, 0.4, 0.47):
            plan = self.scenes([1.9, 5.8, 3.7], overlap)
            free = None
            for scene in plan.scenes:
                begin = scene.start_time + scene.voice_at
                if free is not None:
                    self.assertGreaterEqual(begin, free, overlap)
                    self.assertLess(begin - free, 0.12, overlap)
                free = begin + scene.voice_duration

    def test_a_line_longer_than_its_scene_delays_only_its_neighbour(self):
        plan = make_plan(self.tmp)
        plan.scenes[0].max_duration = 1.5
        for scene, length in zip(plan.scenes, (2.0, 3.0, 3.0)):
            scene.voice_duration, scene.min_duration = length, 0.5
            scene.content_duration = lambda: 0.0
        plan_module.resolve_timeline(plan, 30)
        for _ in plan.scenes:
            if not plan_module.place_voices(plan, 0.04):
                break
            plan_module.resolve_timeline(plan, 30)
        self.assertGreater(plan.scenes[1].voice_delay, 0.4)
        self.assertLessEqual(plan.scenes[2].voice_delay, 0.0)

    def test_captions_start_with_the_voice(self):
        plan = self.scenes([1.9, 5.8, 3.7], 0.4)
        cues = captions.build_cues(plan, None, 0.04)
        for scene in plan.scenes:
            first = min(cue.start for cue in cues if cue.scene == scene.id)
            self.assertAlmostEqual(first, scene.start_time + scene.voice_at, delta=0.05)


@requires_ffmpeg
class PostTests(TempDirCase):
    KIT = {"captions": ["Un.", "Deux.", "Trois."],
           "hashtags": ["#dev", "#cli", "#ia", "#saas", "#démo"],
           "pinned_comment": "Tu testes sur quoi ?"}

    def write(self, **overrides):
        plan = make_plan(self.tmp, **overrides)
        engine = neural.PocketEngine()
        track = voice_module.VoiceTrack(voice_module.VoiceSelection(
            engine, "javert", "javert", "fr", None))
        track.available = True
        target = Path(self.tmp) / "post.md"
        post.write(plan, target, [], track=track)
        return target.read_text(encoding="utf-8")

    def test_the_voice_credit_is_written_without_being_asked(self):
        self.assertIn("Voix : Kyutai Pocket TTS, CC BY 4.0", self.write())

    def test_the_pinned_comment_is_plain_text(self):
        # TikTok shows Markdown marks as they are.
        plan = make_plan(self.tmp)
        plan.scenes[-1].subtitle = "Run `pipx install plume`"
        comment = post.draft(plan)["pinned_comment"]
        self.assertIn("Run pipx install plume\n", comment)
        self.assertNotIn("`", comment)

    def test_three_captions_five_hashtags_and_a_pinned_comment(self):
        text = self.write(post=self.KIT)
        self.assertIn("1. Un.\n2. Deux.\n3. Trois.", text)
        self.assertIn("#dev #cli #ia #saas #démo", text)
        self.assertIn("## Pinned comment\n\nTu testes sur quoi ?", text)
        self.assertNotIn("Assembled from", text)

    def test_a_plan_without_copy_gets_a_draft_that_says_it_is_one(self):
        text = self.write()
        self.assertIn("Assembled from the plan's own sentences", text)
        self.assertEqual(text.split("## Hashtags\n\n")[1].split("\n")[0].count("#"), 5)

    def test_the_wrong_count_is_refused(self):
        problems = []
        post.parse({"captions": ["Un."], "hashtags": ["dev"] * 5}, problems)
        self.assertEqual(len(problems), 6, problems)


class SpeechCheckTests(EnvironmentCase):
    PLAN = {"language": "fr", "scenes": [
        {"id": "a", "voice": "Une commande et tout sort."},
        {"id": "b", "voice": "On lit tout sur un téléphone."}]}

    def check(self, heard, plan=PLAN, available=True, voice=True):
        report = qa.Report(Path("final.mp4"))
        with patch.object(speech, "available", return_value=available), \
                patch.object(ffmpeg, "ffmpeg"), \
                patch.object(speech, "transcribe", return_value=[words(heard)]):
            qa._check_speech(report, Path("final.mp4"), plan, voice)
        return report.checks[0]

    def test_a_transcript_that_matches_passes(self):
        check = self.check("une commande et tout sort on lit tout sur un telephone")
        self.assertEqual(check.status, qa.PASS, check.detail)
        self.assertEqual(check.data["word_error_rate"], 0.0)

    def test_above_fifteen_percent_somebody_must_listen(self):
        check = self.check("une commande et tout sort on rit fou sur un telephone")
        self.assertEqual(check.status, qa.REVIEW)
        self.assertIn("lit tout (b)", check.detail)

    def test_without_a_transcriber_it_never_passes(self):
        check = self.check("", available=False)
        self.assertEqual(check.status, qa.REVIEW)
        self.assertIn("voices install whisper", check.detail)

    def test_silence_is_not_speech(self):
        self.assertEqual(self.check("").status, qa.REVIEW)

    def test_missing_scripted_speech_needs_review(self):
        self.assertEqual(self.check("", voice=False).status, qa.REVIEW)


class CommandLineTests(EnvironmentCase):
    def run_cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(args)
        return code, out.getvalue() + err.getvalue()

    def test_voices_list_shows_licences(self):
        code, text = self.run_cli(["voices", "list"])
        self.assertEqual(code, 0, text)
        self.assertIn("javert", text)
        self.assertIn("CC0", text)

    @requires_ffmpeg
    def test_script_writes_the_teleprompter(self):
        plan = Path(self.tmp) / "edit-plan.json"
        make_clip(Path(self.tmp) / "x.mp4", 320, 180, 2.0, audio=False)
        plan.write_text(json.dumps(minimal_plan("x.mp4")), encoding="utf-8")
        target = Path(self.tmp) / "script.md"
        code, text = self.run_cli(["script", str(plan), "--out", str(target)])
        self.assertEqual(code, 0, text)
        self.assertIn("Voici la promesse.", target.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
