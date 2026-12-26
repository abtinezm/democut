"""Independent review regressions; no model, network or Windows required."""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

from tests.helpers import EnvironmentCase, minimal_plan
from democut import cli, neural, post, qa, speech, venvs, voice
from democut.plan import EditPlan


class VoiceRightsTests(EnvironmentCase):
    def test_auto_never_selects_system_voices(self):
        for system in ('darwin', 'win32', 'linux'):
            self.set_env(DEMOCUT_FAKE_OS=system)
            with patch.object(venvs, 'python_for', return_value=None):
                engine = voice.build_engine('auto')
            self.assertEqual(engine.name, 'none')
            selection = voice.select_voice(engine, 'javert', 'fr')
            self.assertIn('python -m democut voices install pocket', selection.note)

    def test_unsupported_language_stays_silent(self):
        with patch.object(venvs, 'python_for', return_value='python'):
            self.assertEqual(voice.build_engine('auto', language='it').name, 'none')

    def test_explicit_system_voice_warns_in_report_post_and_doctor(self):
        for name, warning in [('say', 'personal, non-commercial use only'),
                              ('sapi', 'commercial rights not verified')]:
            engine = voice.build_engine(name)
            selection = voice.VoiceSelection(engine, 'French voice', 'French voice', 'fr')
            track = voice.VoiceTrack(selection)
            self.assertIn(warning, str(track.to_dict()))
            self.assertIn(warning, ' '.join(track.warnings))
            source = Path(self.tmp) / "fixture.mp4"
            source.touch()
            plan = EditPlan(minimal_plan(source.name), base_dir=self.tmp)
            target = Path(self.tmp) / 'post.md'
            post.write(plan, target, [], track=track)
            self.assertIn(warning, target.read_text(encoding='utf-8'))
            entry = next(item for item in voice.available_engines() if item['engine'] == name)
            self.assertEqual(entry['rights_warning'], warning)

    def test_windows_install_uses_private_interpreter_and_literal_arguments(self):
        root = Path(self.tmp) / 'Zoé démo' / 'pocket'
        python = PureWindowsPath(r'C:\Users\Zoé\démo cut\Scripts\python.exe')
        with patch.object(venvs.plat, 'current_os', return_value='win32'), \
                patch.object(venvs, 'python_for', return_value=None), \
                patch.object(venvs, 'venv_dir', return_value=root), \
                patch.object(venvs, 'interpreter_in', return_value=python), \
                patch.object(venvs, 'find_python', return_value=['py', '-3.12']), \
                patch.object(venvs, '_module_in', return_value=True), \
                patch.object(venvs.ffmpeg, 'run', return_value=(0, '', '')) as run:
            self.assertEqual(venvs.install('pocket', say=lambda _: None), str(python))
        self.assertEqual(run.call_args_list[0].args[0], ['py', '-3.12', '-m', 'venv', str(root)])
        self.assertEqual(run.call_args_list[1].args[0][:4], [str(python), '-m', 'pip', 'install'])
        self.assertIn('tokenizers<1', run.call_args_list[1].args[0])


class HonestSpeechTests(EnvironmentCase):
    def test_missing_narration_cannot_pass_intelligibility(self):
        report = qa.Report(Path('final.mp4'))
        qa._check_speech(report, Path('final.mp4'),
                         {'scenes': [{'id': 'hook', 'voice': 'Bonjour.'}]}, False)
        self.assertEqual(report.checks[0].status, qa.REVIEW)

    def test_silent_ci_accepts_review_but_never_failed_speech(self):
        from tools import ci_check
        path = Path(self.tmp) / 'qa.json'
        for status, expected in [(qa.REVIEW, 0), (qa.FAIL, 1)]:
            path.write_text(json.dumps({'status': status, 'target': 'final.mp4',
                'checks': [{'check': 'speech_intelligibility', 'status': status,
                            'detail': 'scripted speech missing'}]}), encoding='utf-8')
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ci_check.main([str(path), '--allow-silent']), expected)
