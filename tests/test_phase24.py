"""Independent review of look inputs, bundled faces and public interfaces."""

from __future__ import annotations

import copy
import json
import math
import re
import struct
import unittest
from pathlib import Path

from democut import assets, jsonschema, looks, style
from tests.test_mcp import _Case as McpCase
from tests.test_studio import _Studio as StudioCase

ROOT = Path(__file__).resolve().parents[1]
TEN = [slug for slug in looks.available() if slug != looks.HOUSE]


class HostileKnobTests(unittest.TestCase):
    def test_renderer_boundary_keeps_defaults_and_reports_wrong_json_types(self):
        for slug in TEN:
            for name in set(looks.load(slug)["knobs"]) | {"accent"}:
                for value in (None, True, [], {}):
                    with self.subTest(look=slug, knob=name, value=value):
                        worn, notices = style.wear(slug, {name: value})
                        self.assertEqual(worn.knobs, looks.defaults(slug))
                        self.assertTrue(notices)
                        self.assertIn(name, notices[0])

    def test_wrong_json_types_are_validation_errors_for_every_knob(self):
        for slug in looks.available():
            for name in set(looks.load(slug)["knobs"]) | {"accent"}:
                for value in (None, True, False, [], {}, ["#FFFFFF"], {"value": 1}):
                    with self.subTest(look=slug, knob=name, value=value):
                        problems = []
                        kept = style.parse({"look": slug, name: value}, problems, [])
                        self.assertEqual(len(problems), 1)
                        self.assertIn(name, problems[0])
                        self.assertNotIn(name, kept)

    def test_nonfinite_numbers_are_never_valid_settings(self):
        for slug in looks.available() + [None]:
            names = looks.load(slug or looks.DEFAULT)["knobs"]
            for name in set(names) | {"energy", "stickers", "grain"}:
                for value in (math.nan, math.inf, -math.inf):
                    with self.subTest(look=slug, knob=name, value=value):
                        problems = []
                        raw = {name: value}
                        if slug:
                            raw["look"] = slug
                        style.parse(raw, problems, [])
                        self.assertTrue(problems)

    def test_extreme_finite_numbers_clamp_and_report_actual_bounds(self):
        for slug in looks.available():
            for name, knob in looks.load(slug)["knobs"].items():
                if knob["type"] != "range":
                    continue
                for value, expected in ((-1e300, knob["min"]), (1e300, knob["max"]),
                                        (-10**400, knob["min"]), (10**400, knob["max"])):
                    with self.subTest(look=slug, knob=name, value=value):
                        problems, notices = [], []
                        kept = style.parse({"look": slug, name: value}, problems, notices)
                        self.assertEqual(problems, [])
                        self.assertEqual(kept[name], expected)
                        self.assertEqual(len(notices), 1)
                        self.assertIn(name, notices[0])
                        # The values actually passed to both engines stay bounded too.
                        self.assertEqual(style.complete(kept)[name], expected)

    def test_large_json_integers_do_not_overflow_schema_validation(self):
        value = 10**400
        self.assertEqual(jsonschema.problems(value, {"type": "number"}), [])
        self.assertTrue(jsonschema.problems(value, {"type": "number", "maximum": 2}))
        self.assertTrue(jsonschema.problems(-value, {"type": "number", "minimum": 0}))


class LookDataReviewTests(unittest.TestCase):
    def test_raw_files_match_the_schema_and_cannot_hide_behind_the_registry_cache(self):
        schema = looks.schema()
        jsonschema.check_schema(schema)
        for slug in looks.available():
            with self.subTest(look=slug):
                raw = json.loads((looks.LOOKS_DIR / (slug + ".json")).read_text(encoding="utf-8"))
                self.assertEqual(jsonschema.problems(raw, schema), [])
                self.assertEqual(looks.check(raw), [])
                self.assertEqual(raw, looks.load(slug))
                broken = copy.deepcopy(raw)
                broken["knobs"]["energy"]["unexpected"] = True
                self.assertTrue(jsonschema.problems(broken, schema))

    def test_bundled_font_family_names_and_licence_texts_match_the_inventory(self):
        for role, entry in assets.LOOK_FONTS.items():
            with self.subTest(font=role):
                data = assets.font_path(role).read_bytes()
                tables = {data[12 + i * 16:16 + i * 16]:
                          struct.unpack_from(">II", data, 20 + i * 16)
                          for i in range(struct.unpack_from(">H", data, 4)[0])}
                start, _ = tables[b"name"]
                _, count, strings = struct.unpack_from(">HHH", data, start)
                names = set()
                for i in range(count):
                    platform, _, _, name, length, offset = struct.unpack_from(
                        ">HHHHHH", data, start + 6 + i * 12)
                    if platform == 3 and name in (1, 4, 6, 16):
                        names.add(data[start + strings + offset:
                                       start + strings + offset + length].decode("utf-16-be"))
                self.assertIn(entry["libass"], names)
                licence = (assets.LICENSES_DIR / entry["licence_file"]).read_text(encoding="utf-8")
                self.assertIn("Copyright", licence)
                self.assertIn("SIL OPEN FONT LICENSE" if entry["licence"] == "OFL-1.1"
                              else "Apache License", licence)

    def test_tsx_does_not_embed_hex_functional_or_named_art_colours(self):
        # Include CSS strings and SVG attributes, not just six-digit hex literals.
        colour = re.compile(r"#[0-9a-f]{3,8}\b|\b(?:rgb|rgba|hsl|hsla)\s*\("
                            r"|(?<=[\s'\"`,])(?:black|white|gray|grey|red|blue|yellow|"
                            r"green|pink|orange|purple|cyan|magenta)(?=[\s'\"`,])", re.I)
        for path in (ROOT / "motion" / "src").rglob("*.tsx"):
            source = path.read_text(encoding="utf-8")
            source = re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S)
            with self.subTest(component=str(path.relative_to(ROOT))):
                self.assertEqual(colour.findall(source), [])


class McpLookReviewTests(McpCase):
    def test_stdio_client_can_list_and_select_every_look(self):
        client = self.stdio()
        client.open("2025-06-18")
        self.assertIn("list_styles", {item["name"] for item in client.tools()})
        self.assertEqual([item["slug"] for item in client.call("list_styles")["looks"]],
                         looks.available())
        project = client.call("create_project", name="Look review")["id"]
        for slug in looks.available():
            with self.subTest(look=slug):
                result = client.call("set_style", project=project, style={"look": slug})
                self.assertEqual(result["style"], style.complete({"look": slug}))
        self.assertEqual(client.close(), 0)
        self.assertEqual(client.errors, [])


class HttpStudioLookReviewTests(StudioCase):
    def test_http_and_studio_offer_select_and_save_all_looks(self):
        cards = self.do("list_styles")["looks"]
        self.assertEqual([item["slug"] for item in cards], looks.available())
        project = self.project()
        for slug in looks.available():
            with self.subTest(look=slug):
                selected = self.do("set_style", project=project, style={"look": slug})
                self.assertEqual(selected["style"], style.complete({"look": slug}))
                saved = self.studio("save_look", name=slug, style=selected["style"])
                self.assertIn(slug, [item["name"] for item in saved["looks"]])
                status, image = self.ask("GET", "/looks/" + slug + ".jpg", token=False)
                self.assertEqual(status, 200)
                self.assertTrue(image.startswith(b"\xff\xd8"))

    def test_http_clamps_large_valid_json_integers_against_each_look(self):
        project = self.project()
        for slug in TEN:
            with self.subTest(look=slug):
                selected = self.do("set_style", project=project,
                                   style={"look": slug, "energy": 10**400})
                self.assertEqual(selected["style"]["energy"],
                                 looks.load(slug)["knobs"]["energy"]["max"])
                self.assertTrue(any("energy" in note for note in selected["notes"]))

