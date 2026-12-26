"""Independent regressions for the identity, its overlays and its web assets."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from democut import assets, captions, motion, presets, qa, web_assets
from tests.helpers import TempDirCase


class PresetContractTests(TempDirCase):
    def test_overlays_and_accent_text_cannot_silently_disappear(self):
        from democut import render
        from democut.plan import EditPlan
        from tests.test_motion import build_props
        raw = json.loads(Path('examples/cli/edit-plan.json').read_text(encoding='utf-8'))
        for scene in raw['scenes']:
            for kind in ('sticker', 'emoji', 'web_image', 'counter', 'logo'):
                scene.pop(kind, None)
            for key in ('headline', 'title'):
                if key in scene:
                    scene[key] = scene[key].replace('*', '')
        self.assertEqual(render.unsupported_features(EditPlan(raw, self.tmp), None), [])

        raw['scenes'][0].update(sticker='VERBATIM', headline='Neuf fois *vert*')
        plan = EditPlan(raw, self.tmp)
        # In the house look the fallback engine cannot draw them, and says so for each one.
        warnings = '\n'.join(render.unsupported_features(plan, None))
        self.assertIn('stickers', warnings)
        self.assertIn('accent', warnings)
        # The motion engine draws both.
        hook = build_props(self, plan, 'democut').props['scenes'][0]
        self.assertIn(['VERBATIM'], [item.get('lines') for item in hook['overlays']])
        runs = [run for line in hook['headline']['lines'] for run in line]
        self.assertEqual([run['text'] for run in runs if run['accent']], ['vert'])

    def test_every_preset_builds_terminal_hook_and_end_card(self):
        from democut.plan import EditPlan
        from tests.test_motion import build_props
        raw = json.loads(Path('examples/cli/edit-plan.json').read_text(encoding='utf-8'))
        for name in presets.available():
            with self.subTest(preset=name):
                raw['preset'] = name
                built = build_props(self, EditPlan(raw, self.tmp), name)
                self.assertTrue(built.props['scenes'])
                supported = {'cut', 'zoom-punch', 'whip-pan'}
                self.assertTrue(set(presets.load(name)['motion']['transitions']) <= supported)

    def test_every_bundled_font_family_has_ofl_and_french_glyphs(self):
        from democut.fontmetrics import metrics
        for role, filename in assets.FONT_ROLES.items():
            family = filename.split('-')[0].replace('96pt', '')
            licence = (assets.LICENSES_DIR / (family + '-OFL.txt')).read_text(encoding='utf-8')
            self.assertIn('SIL OPEN FONT LICENSE', licence)
            for char in 'ÉéÀàèêùçœ':
                self.assertTrue(metrics(role).has(char), (role, char))


class AssetReviewTests(TempDirCase):
    def setUp(self):
        super().setUp()
        # No web-asset test may reach the network, even on a connected host.
        self.network = mock.patch.object(web_assets, '_open', side_effect=AssertionError('unexpected network'))
        self.network.start()
        self.addCleanup(self.network.stop)
        self.request = dict(kind='image', query='montage vidéo', provider='openverse', pick=None)
        self.record = dict(id=web_assets.Library.key(self.request), kind='image', file='photo.jpg',
                           title='Écran', author='Élodie', licence='CC BY 4.0',
                           licence_url='https://creativecommons.org/licenses/by/4.0/',
                           source_url='https://example.org/photo', provider='Openverse',
                           download_url='https://example.org/photo.jpg', width=1000, height=800)

    def test_search_refuses_missing_provenance_and_restricted_licences(self):
        for field in ('author', 'source_url', 'licence'):
            for missing in ('', None, 42):
                with self.subTest(field=field, missing=missing), mock.patch.dict(web_assets.SEARCHES,
                        openverse=lambda query: [dict(self.record, **{field: missing})]):
                    with self.assertRaises(web_assets.AssetError):
                        web_assets.search('montage', 'openverse')
        for licence in ('unknown', 'CC BY-NC 4.0', 'CC BY-SA 4.0', 'CC BY-ND 4.0'):
            with self.subTest(licence=licence), mock.patch.dict(web_assets.SEARCHES,
                    openverse=lambda query: [dict(self.record, licence=licence)]):
                with self.assertRaises(web_assets.AssetError):
                    web_assets.search('montage', 'openverse')

    def test_offline_cache_rejects_unlicensed_records(self):
        root = Path(self.tmp)
        (root / 'photo.jpg').write_bytes(b'cached')
        record = dict(self.record, licence='')
        (root / 'assets.json').write_text(json.dumps({'assets': [record]}), encoding='utf-8')
        library = web_assets.Library(root, allow_network=False)
        self.assertIsNone(library.get(self.request))
        self.assertTrue(library.warnings)

    def test_offline_valid_cache_and_credit_preserve_provenance(self):
        root = Path(self.tmp)
        (root / 'photo.jpg').write_bytes(b'cached')
        (root / 'assets.json').write_text(json.dumps({'assets': [self.record]}), encoding='utf-8')
        record = web_assets.Library(root, allow_network=False).get(self.request)
        credit = '\n'.join(web_assets.credits([record]))
        for field in ('author', 'licence', 'source_url'):
            self.assertIn(record[field], credit)

    def test_uncached_offline_and_failed_network_fall_back(self):
        self.assertIsNone(web_assets.Library(self.tmp, False).get(self.request))
        library = web_assets.Library(self.tmp)
        with mock.patch.object(library, '_fetch_image', side_effect=web_assets.AssetError('offline')):
            self.assertIsNone(library.get(self.request))
        self.assertTrue(library.warnings)

    def test_invalid_cached_paths_are_omitted_offline(self):
        root = Path(self.tmp)
        for filename in (None, '../outside.jpg', 'C:\\Users\\Élodie\\photo.jpg'):
            record = dict(self.record)
            if filename is None:
                record.pop('file')
            else:
                record['file'] = filename
            (root / 'assets.json').write_text(
                json.dumps({'assets': [record]}), encoding='utf-8')
            with self.subTest(filename=filename):
                library = web_assets.Library(root, allow_network=False)
                self.assertIsNone(library.get(self.request))
                self.assertTrue(library.warnings)

    def test_logo_cannot_assign_unverified_blanket_licence(self):
        library = web_assets.Library(self.tmp)
        with mock.patch.object(web_assets, 'fetch', return_value=b'<svg><path d="M0 0"/></svg>'):
            self.assertIsNone(library.get(dict(kind='logo', name='github')))
        self.assertTrue(library.warnings)


class CaptionReviewTests(unittest.TestCase):
    def test_phrase_chunks_keep_three_word_limit_for_linking_phrases(self):
        tokens = captions.pop_tokens('Une de tes vidéos montre le résultat.')
        cuts = captions.chunk_words(tokens, [0.3] * len(tokens), lambda words: True)
        chunks = [tokens[left:right] for left, right in zip([0] + cuts, cuts)]
        self.assertTrue(all(1 <= len(chunk) <= 3 for chunk in chunks), chunks)
        self.assertEqual([word for chunk in chunks for word in chunk], tokens)

    def test_pop_font_never_drops_below_floor_for_odd_requested_size(self):
        scene = SimpleNamespace(id='one', voice='Démonstration', voice_duration=1.0,
                                start_time=0.0, duration=2.0)
        pops = captions.build_pops(SimpleNamespace(scenes=[scene]), None, 0.1, 79, 72,
                                   100, lambda words, size: size * 10)
        # The preset's floor holds for every pop that fits; one word too wide for
        # the column may go down to what a phone still reads, never under.
        self.assertEqual(pops[0].size, captions.POP_FLOOR)
        self.assertGreaterEqual(captions.POP_FLOOR, 64)

    def test_phrase_chunks_preserve_accents_and_french_punctuation(self):
        tokens = captions.pop_tokens('Élodie montre la vidéo : « déjà prête ! »')
        cuts = captions.chunk_words(tokens, [0.3] * len(tokens), lambda words: True)
        chunks = [tokens[left:right] for left, right in zip([0] + cuts, cuts)]
        self.assertEqual([word for chunk in chunks for word in chunk], tokens)
        self.assertTrue(all(not captions.ends_weakly(chunk[-1]) for chunk in chunks[:-1]))
        self.assertIn('Élodie', tokens)
        self.assertFalse(any(token in (':', '!', '»') for token in tokens))
