"""Presets are data: every one must carry the full key set the renderer reads."""

from __future__ import annotations

from pathlib import Path

from tests.helpers import (
    TempDirCase,
    make_clip,
    minimal_plan,
    requires_ffmpeg,
)

from democut import ffmpeg, presets
from democut.plan import EditPlan


def _hex_to_rgb(colour: str):
    value = colour.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


class AvailableTests(TempDirCase):
    def test_studio_terminal_and_light_are_all_available(self):
        self.assertEqual(set(presets.available()), {"democut", "studio", "terminal", "light"})


class ShapeTests(TempDirCase):
    """Every preset must offer the same keys as ``studio``, the reference shape."""

    def test_every_preset_has_the_studio_key_set(self):
        studio = presets.load("studio")
        for name in presets.available():
            preset = presets.load(name)
            self.assertEqual(set(preset), set(studio), "top-level keys of %r" % name)
            for section in ("colours", "layout", "terminal", "caption", "voice", "audio"):
                self.assertEqual(
                    set(preset[section]), set(studio[section]),
                    "%s keys of %r" % (section, name),
                )

    def test_every_colour_is_a_hex_triplet(self):
        for name in presets.available():
            colours = presets.load(name)["colours"]
            for key, value in colours.items():
                self.assertTrue(
                    isinstance(value, str) and value.startswith("#") and len(value) == 7,
                    "%s.colours.%s = %r is not #RRGGBB" % (name, key, value),
                )

    def test_unknown_preset_raises(self):
        with self.assertRaises(ValueError):
            presets.load("neon-cyberpunk")


@requires_ffmpeg
class RenderedAppearanceTests(TempDirCase):
    """Each preset must actually change what gets rendered, not just its JSON."""

    def test_the_background_colour_matches_the_preset(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0, audio=False)
        for name in presets.available():
            with self.subTest(preset=name):
                raw = minimal_plan(clip, preset=name)
                raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
                plan = EditPlan(raw, base_dir=self.tmp)
                out = Path(self.tmp) / ("out-%s" % name)

                from democut import render as render_module

                result = render_module.render(plan, out, voice_engine="none", crf=30)
                # A patch of open ground, left of every line of type and clear
                # of the bands some looks draw at the top and the bottom.
                data, _, _ = ffmpeg.read_rgb_frame(result.final, 0.05, crop=(4, 1100, 8, 8))
                sampled = ffmpeg.mean_rgb(data)
                expected = _hex_to_rgb(
                    render_module.preset_for(plan)[0]["colours"]["background"])
                for channel_index in range(3):
                    self.assertAlmostEqual(
                        sampled[channel_index], expected[channel_index], delta=12,
                        msg="preset %s: sampled %r vs expected %r" % (name, sampled, expected),
                    )

    def test_light_and_studio_are_visibly_different(self):
        clip = make_clip(self.path("clip.mp4"), duration=2.0, audio=False)
        paths = {}
        from democut import render as render_module

        for name in ("studio", "light"):
            raw = minimal_plan(clip, preset=name)
            raw["voice"] = {"name": "Jacques", "rate": 180, "engine": "none"}
            plan = EditPlan(raw, base_dir=self.tmp)
            out = Path(self.tmp) / ("cmp-%s" % name)
            result = render_module.render(plan, out, voice_engine="none", crf=30)
            paths[name] = result.final

        studio_data, _, _ = ffmpeg.read_rgb_frame(paths["studio"], 0.05, crop=(4, 20, 8, 8))
        light_data, _, _ = ffmpeg.read_rgb_frame(paths["light"], 0.05, crop=(4, 20, 8, 8))
        studio_rgb = ffmpeg.mean_rgb(studio_data)
        light_rgb = ffmpeg.mean_rgb(light_data)
        # studio is near-black, light is near-white: sum of channels must differ a lot.
        self.assertGreater(sum(light_rgb) - sum(studio_rgb), 300)


if __name__ == "__main__":
    import unittest

    unittest.main()
