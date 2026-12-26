"""Brand profiles: a small, reusable colour/voice override on top of a preset."""

from __future__ import annotations

import json
from pathlib import Path

from tests.helpers import TempDirCase

from democut import brand as brand_module
from democut import presets


class LoadTests(TempDirCase):
    def _write(self, data) -> str:
        path = Path(self.path("brand.json"))
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)

    def test_a_minimal_profile_loads(self):
        path = self._write({"name": "Acme", "colours": {"accent": "#FF6600"}})
        profile = brand_module.load(path)
        self.assertEqual(profile["name"], "Acme")
        self.assertEqual(profile["colours"]["accent"], "#FF6600")

    def test_name_defaults_to_the_file_stem(self):
        path = self._write({"colours": {"accent": "#FF6600"}})
        profile = brand_module.load(path)
        self.assertEqual(profile["name"], "brand")

    def test_an_unknown_colour_key_is_rejected(self):
        path = self._write({"colours": {"sparkle": "#FF6600"}})
        with self.assertRaises(brand_module.BrandError):
            brand_module.load(path)

    def test_a_non_hex_colour_is_rejected(self):
        path = self._write({"colours": {"accent": "orange"}})
        with self.assertRaises(brand_module.BrandError):
            brand_module.load(path)

    def test_voice_rate_must_be_an_integer(self):
        path = self._write({"voice": {"rate": "fast"}})
        with self.assertRaises(brand_module.BrandError):
            brand_module.load(path)

    def test_an_unknown_voice_engine_is_rejected(self):
        path = self._write({"voice": {"engine": "cloud"}})
        with self.assertRaises(brand_module.BrandError):
            brand_module.load(path)

    def test_not_json_is_rejected(self):
        path = Path(self.path("brand.json"))
        path.write_text("not json", encoding="utf-8")
        with self.assertRaises(brand_module.BrandError):
            brand_module.load(str(path))

    def test_a_json_array_is_rejected(self):
        path = Path(self.path("brand.json"))
        path.write_text("[1, 2, 3]", encoding="utf-8")
        with self.assertRaises(brand_module.BrandError):
            brand_module.load(str(path))

    def test_a_missing_file_is_rejected(self):
        with self.assertRaises(brand_module.BrandError):
            brand_module.load(self.path("does-not-exist.json"))

    def test_full_profile_with_accented_source_label(self):
        path = self._write({
            "name": "Élodie Studio",
            "colours": {"accent": "#FF6600", "terminal_command": "#00FF88"},
            "voice": {"name": "Thomas", "rate": 170, "engine": "say"},
            "source_label": "Démo Élodie",
        })
        profile = brand_module.load(path)
        self.assertEqual(profile["source_label"], "Démo Élodie")
        self.assertEqual(profile["voice"]["name"], "Thomas")


class ApplyToPresetTests(TempDirCase):
    def test_brand_colours_override_the_preset(self):
        preset = presets.load("studio")
        brand = {"colours": {"accent": "#FF6600"}, "voice": {}, "source_label": None}
        merged = brand_module.apply_to_preset(preset, brand)
        self.assertEqual(merged["colours"]["accent"], "#FF6600")

    def test_unrelated_colours_are_kept(self):
        preset = presets.load("studio")
        brand = {"colours": {"accent": "#FF6600"}, "voice": {}, "source_label": None}
        merged = brand_module.apply_to_preset(preset, brand)
        self.assertEqual(merged["colours"]["background"], preset["colours"]["background"])

    def test_the_original_preset_dict_is_not_mutated(self):
        preset = presets.load("studio")
        original_accent = preset["colours"]["accent"]
        brand = {"colours": {"accent": "#FF6600"}, "voice": {}, "source_label": None}
        brand_module.apply_to_preset(preset, brand)
        self.assertEqual(preset["colours"]["accent"], original_accent)

    def test_layout_and_other_sections_pass_through_untouched(self):
        preset = presets.load("studio")
        brand = {"colours": {}, "voice": {}, "source_label": None}
        merged = brand_module.apply_to_preset(preset, brand)
        self.assertEqual(merged["layout"], preset["layout"])


if __name__ == "__main__":
    import unittest

    unittest.main()
