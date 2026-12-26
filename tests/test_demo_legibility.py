"""Regressions for source text that passed QA but was unreadable at 360 px."""
import json
import unittest
from pathlib import Path
from democut import presets, render
from tools import make_demo_app as app, make_demo_skill_artifact as artifact


class DemoSourceLegibilityTests(unittest.TestCase):
    def test_app_action_task_text_is_at_least_twelve_phone_pixels(self):
        raw = json.loads(Path('examples/app-capture/edit-plan.json').read_text(encoding='utf-8'))
        scene = next(s for s in raw['scenes'] if s['id'] == 'saisie')
        stage = presets.load('studio')['layout']['stage']
        scale = min((stage['w'] - 28) / scene['focus']['w'],
                    (stage['h'] - 28) / scene['focus']['h'])
        self.assertGreaterEqual(app.UI_SIZE * scale / 3, 12)

    def test_artifact_body_is_readable_when_the_entire_page_is_contained(self):
        layout = presets.load('terminal')['layout']
        stage = layout['stage']
        captioned_height = (stage['y'] + stage['h'] - layout['stage_top_bare']
                            - render.ARTIFACT_CAPTION_SIZE - 36)
        height = min(stage['h'], captioned_height)
        scale = min((stage['w'] - 28) / artifact.WIDTH,
                    (height - 28) / artifact.HEIGHT)
        self.assertGreaterEqual(artifact.BODY_SIZE * scale / 3, 12)
        rows = artifact.body_rows()
        self.assertLessEqual(max(len(row) for row in rows), artifact.BODY_COLUMNS)
        # Wrapped source lines must remain complete, including French accents.
        original = ' '.join(text for kind, text in artifact.LINES if kind == 'bullet')
        self.assertEqual(' '.join(rows), original)
        self.assertLessEqual(artifact.content_bottom(), artifact.HEIGHT - 40)

    def test_app_result_focus_preserves_the_larger_task_text(self):
        raw = json.loads(Path('examples/app-capture/edit-plan.json').read_text(encoding='utf-8'))
        scene = next(s for s in raw['scenes'] if s['id'] == 'resultat')
        # Conservative sans advance: protect the longest line and its accents.
        text_right = app.TEXT_X + len(app.NEW_TASK) * app.UI_SIZE * 0.55
        focus = scene['focus']
        self.assertGreaterEqual(focus['x'] + focus['w'], text_right)
        self.assertLessEqual(focus['x'], app.LIST_X)

    def test_the_app_plan_uses_the_generator_constants(self):
        raw = json.loads(Path('examples/app-capture/edit-plan.json').read_text(encoding='utf-8'))
        scenes = {scene['id']: scene for scene in raw['scenes']}
        self.assertEqual(scenes['saisie']['focus'], app.FOCUS_ENTRY)
        self.assertEqual(scenes['resultat']['focus'], app.FOCUS_LIST)
        # Each click lands on the moment the interface reacts to it.
        moments = []
        for scene in (scenes['saisie'], scenes['resultat']):
            start = float(scene['in'].split(':')[-1])
            moments.extend(round(start + click['at'], 2) for click in scene['clicks'])
        self.assertEqual(moments, [app.T_FOCUS, app.T_ADD, app.T_TICK])
        for scene in (scenes['saisie'], scenes['resultat']):
            mask = scene['masks'][0]
            self.assertLessEqual(mask['x'], app.BADGE['x'])
            self.assertLessEqual(mask['y'], app.BADGE['y'])
            self.assertGreaterEqual(mask['x'] + mask['w'], app.BADGE['x'] + app.BADGE['w'])
            self.assertGreaterEqual(mask['y'] + mask['h'], app.BADGE['y'] + app.BADGE['h'])
