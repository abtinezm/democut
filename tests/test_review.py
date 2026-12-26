"""Phase 2 regressions: source safety, round trips and Windows contracts."""
import copy
import json
from pathlib import Path, PureWindowsPath
from unittest import mock

from democut import ffmpeg, platform_support as plat, render, voice, qa
from democut.plan import EditPlan, PlanError, parse_timecode
from tests.helpers import TempDirCase, minimal_plan, requires_ffmpeg


class ReviewTests(TempDirCase):
    def plan(self, source=None):
        source = source or Path(self.tmp) / 'rush.mp4'
        source.write_bytes(b'original source')
        return EditPlan(minimal_plan(source), self.tmp)

    def test_render_rejects_source_inside_output_before_deleting_work(self):
        out = Path(self.tmp) / 'out'
        work = out / '.work'
        work.mkdir(parents=True)
        source = work / 'rush.mp4'
        plan = self.plan(source)
        with self.assertRaisesRegex(render.RenderError, 'source|input'):
            render.render(plan, out, voice_engine='none')
        self.assertEqual(source.read_bytes(), b'original source')

    def test_render_rejects_plan_inside_output(self):
        plan = self.plan()
        plan.path = str(Path(self.tmp) / 'out' / 'edit-plan.json')
        with self.assertRaisesRegex(render.RenderError, 'source|input'):
            render.render(plan, Path(self.tmp) / 'out', voice_engine='none')

    def test_resolved_plan_preserves_every_scene_and_voice_setting(self):
        plan = self.plan()
        raw = copy.deepcopy(plan.raw)
        raw['voice'].update(engine='files', dir=self.tmp)
        raw['scenes'][0].update(tail=0.12, min_duration=1.1, max_duration=1.9)
        raw['scenes'][1] = dict(id='proof', type='terminal', label='Proof',
                                lines=[dict(text='démo', kind='result', at=0.2)],
                                voice='Voici.', evidence='session.txt')
        plan = EditPlan(raw, self.tmp)
        restored = EditPlan(plan.to_dict(), self.tmp)
        self.assertEqual(restored.scenes[0].title, plan.scenes[0].title)
        self.assertEqual(restored.scenes[0].tail, 0.12)
        self.assertEqual(restored.scenes[1].lines[0].text, 'démo')
        self.assertEqual(restored.voice_engine, 'files')
        self.assertEqual(restored.voice_dir, self.tmp)

    def test_nonfinite_timecodes_are_rejected(self):
        for value in (float('nan'), float('inf'), -float('inf')):
            with self.subTest(value=value), self.assertRaises(PlanError):
                parse_timecode(value)

    def test_nonfinite_geometry_and_duration_are_rejected(self):
        for field in ('min_duration', 'max_duration'):
            for value in (float('nan'), float('inf'), -1):
                raw = copy.deepcopy(self.plan().raw)
                raw['scenes'][1][field] = value
                with self.subTest(field=field, value=value), self.assertRaises(PlanError):
                    EditPlan(raw, self.tmp)
        raw = copy.deepcopy(self.plan().raw)
        raw['scenes'][1]['zoom'] = dict(x=float('inf'), y=0, w=10, h=10)
        with self.assertRaises(PlanError):
            EditPlan(raw, self.tmp)

    def test_qa_flags_unsourced_numbers(self):
        plan = self.plan()
        plan.scenes[0].voice = 'Gagnez 99 pour cent.'
        report = qa.Report(Path(self.tmp) / 'final.mp4')
        qa._check_editorial(report, plan.to_dict())
        self.assertEqual(report.status, qa.REVIEW)

    def test_windows_ffprobe_next_to_overridden_ffmpeg(self):
        binary = r"C:\Users\Élodie\Démo d'été\ffmpeg.exe"
        expected = str(PureWindowsPath(binary).with_name('ffprobe.exe'))
        with mock.patch.object(plat, 'current_os', return_value='win32'), \
             mock.patch.object(plat, 'find_binary', return_value=None), \
             mock.patch.object(ffmpeg, 'find_ffmpeg', return_value=binary), \
             mock.patch.object(Path, 'is_file', return_value=True), \
             mock.patch('os.access', return_value=True):
            self.assertEqual(ffmpeg.find_ffprobe(), expected)

    def test_sapi_sets_utf8_console_encoding(self):
        self.assertIn('[Console]::OutputEncoding', voice.SAPI_SCRIPT)

    def test_sapi_receives_absolute_paths_and_uninterpolated_text(self):
        engine = voice.SapiEngine()
        text = "à l'écran; $(Write-Host injected)"
        work = Path(self.tmp) / "Démo d'été"
        work.mkdir()
        with mock.patch.object(engine, 'available', return_value=True), \
             mock.patch.object(engine, '_invoke', return_value=(1, '', 'test')) as invoke:
            with self.assertRaises(voice.VoiceUnavailable):
                engine.synthesize(text, work / 'voice.wav', 'Hortense', 180, work)
        argv = invoke.call_args.args[1]
        self.assertNotIn(text, argv)
        self.assertEqual(Path(argv[argv.index('-TextPath') + 1]).read_text(encoding='utf-8'), text)
        self.assertTrue(Path(argv[argv.index('-OutPath') + 1]).is_absolute())

    def test_auto_honors_plan_engine(self):
        plan = self.plan()
        plan.voice_engine = 'none'
        with mock.patch.object(voice, 'build_engine', wraps=voice.build_engine) as build:
            voice.synthesize_plan(plan, Path(self.tmp) / 'v')
        self.assertEqual(build.call_args.args[0], 'none')

    def test_inspect_rejects_source_in_output(self):
        from democut.inspect import inspect_source
        source = Path(self.tmp) / 'contact-sheet.jpg'
        source.write_bytes(b'original')
        with mock.patch.object(ffmpeg, 'probe', return_value=ffmpeg.MediaInfo(str(source), 'mock')):
            with self.assertRaisesRegex(render.RenderError, 'input'):
                inspect_source(source, self.tmp)
        self.assertEqual(source.read_bytes(), b'original')

    @requires_ffmpeg
    def test_doctor_reports_failed_synthesis_despite_voice_catalog(self):
        from democut.cli import collect_doctor
        engine = mock.Mock()
        engine.name = 'say'
        engine.available.return_value = True
        engine.list_voices.return_value = [dict(name='Jacques', locale='fr_FR')]
        engine.synthesize.side_effect = voice.VoiceUnavailable('no audio')
        with mock.patch.object(voice, 'build_engine', return_value=engine):
            report = collect_doctor()
        check = next(c for c in report['checks'] if c['name'] == 'voice_fr')
        self.assertFalse(check['ok'])
        self.assertIn('no audio', check['detail'])

    def test_capture_timecodes_and_regions_must_fit_real_media(self):
        info = ffmpeg.MediaInfo('rush.mp4', 'mock')
        info.duration = 2.0
        video = ffmpeg.Stream(0, 'video', 'h264')
        video.width, video.height, video.rotation = 1600, 900, 90
        info.streams = [video]
        for change in (dict(out=3), dict(zoom=dict(x=850, y=0, w=100, h=100)),
                       dict(masks=[dict(x=0, y=1590, w=100, h=20)])):
            raw = copy.deepcopy(self.plan().raw)
            raw['scenes'][1].update(change)
            plan = EditPlan(raw, self.tmp)
            with mock.patch.object(ffmpeg, 'probe', return_value=info):
                with self.assertRaisesRegex(render.RenderError, 'range|bounds'):
                    render.render(plan, Path(self.tmp) / 'out', voice_engine='none')

    def test_ci_accepts_review_exit_but_not_error_or_failure(self):
        from tools import ci_run
        for code, expected in ((0, 0), (3, 0), (1, 1), (2, 2)):
            with mock.patch.object(ci_run.subprocess, 'run',
                                   return_value=mock.Mock(returncode=code)) as run:
                self.assertEqual(ci_run.main(['doctor']), expected)
            self.assertFalse(run.call_args.kwargs['shell'])

    def test_ci_never_tolerates_failed_audio(self):
        from tools import ci_check
        path = Path(self.tmp) / 'qa.json'
        path.write_text(json.dumps(dict(status='fail', target='final.mp4', checks=[
            dict(check='audio_level', status='fail', detail='broken')
        ])), encoding='utf-8')
        self.assertEqual(ci_check.main([str(path), '--allow-silent']), 1)

    def test_ci_tolerates_an_unmeasured_rhythm_only_from_ffmpeg(self):
        from tools import ci_check
        path = Path(self.tmp) / 'qa.json'
        for status, flags, expected in (
                ('needs_review', ['--ffmpeg-engine'], 0),
                ('needs_review', [], 1), ('needs_review', ['--allow-silent'], 1),
                ('fail', ['--ffmpeg-engine'], 1)):
            path.write_text(json.dumps(dict(status=status, target='final.mp4', checks=[
                dict(check='rhythm', status=status, detail='pace')
            ])), encoding='utf-8')
            self.assertEqual(ci_check.main([str(path)] + flags), expected)

    def test_editorial_limits_are_strict(self):
        plan = self.plan().to_dict()
        for field, value in (('hook_end', 2.0), ('proof_start', 5.0)):
            data = copy.deepcopy(plan)
            data[field] = value
            report = qa.Report(Path(self.tmp) / 'final.mp4')
            qa._check_editorial(report, data)
            self.assertEqual(report.status, qa.REVIEW)

    def test_cover_is_rejected_to_preserve_useful_capture_content(self):
        raw = copy.deepcopy(self.plan().raw)
        raw['scenes'][1]['fit'] = 'cover'
        with self.assertRaises(PlanError):
            EditPlan(raw, self.tmp)

    def test_windows_binary_discovery_uses_override_before_path(self):
        binary = r"C:\Users\Élodie\Démo d'été\ffmpeg.exe"
        with mock.patch.dict('os.environ', {'DEMOCUT_FFMPEG': binary}), \
             mock.patch.object(Path, 'is_file', return_value=True), \
             mock.patch('os.access', return_value=True), \
             mock.patch.object(plat.shutil, 'which') as which:
            self.assertEqual(plat.find_binary('ffmpeg', 'DEMOCUT_FFMPEG', 'win32'), binary)
            which.assert_not_called()

    def test_ffprobe_json_rotation_and_audio(self):
        data = dict(format=dict(duration='2.0'), streams=[
            dict(index=0, codec_type='video', codec_name='h264', width=1600, height=900,
                 pix_fmt='yuv420p', avg_frame_rate='30/1', side_data_list=[dict(rotation=90)]),
            dict(index=1, codec_type='audio', codec_name='aac', sample_rate='48000',
                 channel_layout='stereo')])
        with mock.patch.object(ffmpeg, 'run', return_value=(0, json.dumps(data), '')):
            info = ffmpeg._probe_with_ffprobe('ffprobe.exe', 'rush.mp4')
        self.assertEqual(info.display_size(), (900, 1600))
        self.assertEqual(info.audio.sample_rate, 48000)

    @requires_ffmpeg
    def test_doctor_validates_provided_audio(self):
        from democut.cli import collect_doctor
        from tests.helpers import make_voice_file
        make_voice_file(Path(self.tmp) / 'hook.wav', 1.2)
        report = collect_doctor(voice_dir=self.tmp)
        check = next(c for c in report['checks'] if c['name'] == 'voice_fr')
        self.assertTrue(check['ok'], check['detail'])
