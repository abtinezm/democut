"""The art directions a video can wear. A look is data, checked by a schema.

``<slug>.json`` holds a palette of named roles, the look's *own* knobs with
their bounds, the contrast pairs that must hold whatever the knobs say, and how
the engines wear it: faces, tones, caption, transitions, sound mood. Drawing is
the only part that is code: ``motion/src/looks/<slug>.tsx``, which reads every
colour and number from the props this file ends up in.

``salle-de-montage`` is the house look of phases 10 to 21. It has no ``engine``
section because the presets are its engine (see ``style.py``).
"""

from __future__ import annotations

import copy
import itertools
import json
import math
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from democut import assets, jsonschema, oklch, theme

LOOKS_DIR = Path(__file__).resolve().parent
DEFAULT = "riso-zine"
HOUSE = "salle-de-montage"
SCHEMA_FILE = "look.schema.json"

# What people already type for energy and stickers works on every look.
PORTABLE = {"energy": ("calme", "normal", "punchy"), "stickers": ("off", "peu", "beaucoup")}
# Written on a tone, on a result line: text, whatever the look.
TEXT_CONTRAST = 4.5
# The line through the logo's C on its ground: 3:1 once encoded.
CUT_CONTRAST = 3.3

_CACHE = {}  # type: Dict[str, Dict]


class Worn(NamedTuple):
    """A look with every knob set and the palette that gives."""

    slug: str
    knobs: Dict[str, Any]
    palette: Dict[str, str]


def _read() -> Dict[str, Dict]:
    if not _CACHE:
        found = [json.loads(path.read_text(encoding="utf-8"))
                 for path in LOOKS_DIR.glob("*.json") if path.name != SCHEMA_FILE]
        for look in sorted(found, key=lambda item: item["order"]):
            _CACHE[look["slug"]] = look
    return _CACHE


def available() -> List[str]:
    """Every slug, the default first and the house look last."""
    return list(_read())


def load(slug: str = DEFAULT) -> Dict:
    looks = _read()
    if slug not in looks:
        raise ValueError("unknown look %r (available: %s)" % (slug, ", ".join(looks)))
    return copy.deepcopy(looks[slug])


def schema() -> Dict:
    return json.loads((LOOKS_DIR / SCHEMA_FILE).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Knobs
# --------------------------------------------------------------------------

def _portable(name: str, knob: Dict, value: Any) -> Any:
    """``calme`` or ``beaucoup`` on a range, ``0.7`` or ``1`` on a list of words."""
    words = PORTABLE.get(name)
    if not words:
        return value
    number = isinstance(value, (int, float)) and not isinstance(value, bool)
    if knob["type"] == "range" and value in words:
        middle = knob["default"] if name == "energy" else min(1, knob["max"])
        return (knob["min"], middle, knob["max"])[words.index(value)]
    if knob["type"] == "choice" and number:
        steps = (0.85, 1.15) if name == "energy" else (0.5, 1.5)
        return words[sum(1 for step in steps if value > step)]
    return value


def expected(knob: Dict) -> str:
    if knob["type"] == "range":
        return "%g to %g" % (knob["min"], knob["max"])
    return ", ".join(knob["options"]) + (" or #RRGGBB" if knob.get("custom") else "")


def set_knob(name: str, knob: Dict, value: Any) -> Tuple[Any, Optional[str]]:
    """The value the look keeps, and a notice when it had to be brought back in
    bounds. ``ValueError`` when it is not a value of this knob at all."""
    # Validate before converting portable numbers to words: NaN must not become
    # "calme", and infinity is not a JSON number that can be clamped.
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("expected %s, got %r" % (expected(knob), value))
    value = _portable(name, knob, value)
    if knob["type"] == "range":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            raise ValueError("expected %s, got %r" % (expected(knob), value))
        kept = min(knob["max"], max(knob["min"], value))
        if isinstance(knob["step"], int):
            kept = int(round(kept))
        notice = None if kept == value else "%s %s -> %g (%g-%g)" % (
            name, str(value), kept, knob["min"], knob["max"])
        return kept, notice
    if not isinstance(value, str) or value not in knob["options"]:
        raise ValueError("expected one of %s, got %r" % (expected(knob), value))
    return value, None


def defaults(slug: str) -> Dict[str, Any]:
    return {name: knob["default"] for name, knob in load(slug)["knobs"].items()}


def palette_of(look: Dict, knobs: Dict[str, Any]) -> Dict[str, str]:
    """The palette after the choices, then after the pairs of choices."""
    palette = dict(look["palette"])
    chosen = [knob["options"].get(knobs[name], {}) for name, knob in look["knobs"].items()
              if knob["type"] == "choice"]
    for option in chosen:
        palette.update(option.get("set", {}))
    for option in chosen:
        for pair, roles in option.get("when", {}).items():
            name, _, value = pair.partition("=")
            if knobs.get(name) == value:
                palette.update(roles)
    return palette


def wear(slug: str, values: Dict[str, Any]) -> Tuple[Worn, List[str]]:
    """``slug`` with ``values``. What the look has no knob for is left out, and said."""
    look, notices = load(slug), []  # type: Tuple[Dict, List[str]]
    knobs = defaults(slug)
    for name, value in values.items():
        knob = look["knobs"].get(name)
        if knob is None:
            notices.append("%s: the look %s has no such knob, left out (it has %s)"
                           % (name, slug, ", ".join(look["knobs"])))
            continue
        try:
            knobs[name], notice = set_knob(name, knob, value)
        except ValueError as exc:
            notices.append("%s: %s with the look %s; %s kept"
                           % (name, exc, slug, knobs[name]))
            continue
        if notice:
            notices.append(notice)
    return Worn(slug, knobs, palette_of(look, knobs)), notices


# --------------------------------------------------------------------------
# Colour
# --------------------------------------------------------------------------

def shades(look: Dict, palette: Dict[str, str]) -> List[str]:
    """What tells a look at a glance: its ground, its colour, what it prints behind a word."""
    engine = look["engine"]
    return [palette[engine["colours"]["background"]], palette[engine["colours"]["accent"]],
            palette[engine["tones"]["ink"]["highlight"]["ground"]]]


def pairs(look: Dict) -> List[Sequence]:
    """Every pair that carries text: the declared ones, each with its own floor
    (4 is enough for the 100 px type of a poster), then the engine's own."""
    found = [tuple(pair) for pair in look["contrast"]]
    engine = look.get("engine")
    if engine:
        colours = engine["colours"]
        drawn = [(colours[name], colours["terminal_background"])
                 for name in ("terminal_text", "terminal_command")]
        drawn.append((colours["terminal_result_ink"], colours["terminal_result"]))
        for tone in engine["tones"].values():
            drawn += [(tone["ink"], tone["ground"]),
                      (tone["highlight"]["ink"], tone["highlight"]["ground"])]
        for pair in drawn:
            if pair not in [known[:2] for known in found]:
                found.append(pair + (TEXT_CONTRAST,))
        found += [(tone["cut"], tone["ground"], CUT_CONTRAST) for tone in engine["tones"].values()]
    return found


def colour(palette: Dict[str, str], role: Any) -> str:
    """A role, or the mix ``[role, role, share]``."""
    if isinstance(role, str):
        return palette[role]
    one, other = (palette[name].lstrip("#") for name in role[:2])
    return "#" + "".join("%02X" % int(round(
        int(one[at:at + 2], 16) * (1 - role[2]) + int(other[at:at + 2], 16) * role[2]))
        for at in (0, 2, 4))


def too_close_pairs(look: Dict, palette: Dict[str, str]) -> List[Tuple]:
    """The pairs under their floor, with the ratio they reach."""
    return [(ink, ground, ratio, least) for ink, ground, least in pairs(look)
            for ratio in [theme.contrast(colour(palette, ink), colour(palette, ground))]
            if ratio < least]


def too_close(look: Dict, palette: Dict[str, str]) -> List[str]:
    return ["%s on %s: %.2f, under %g" % pair for pair in too_close_pairs(look, palette)]


def tinted(worn: Worn, accent: str) -> Tuple[Worn, List[str]]:
    """The look with a free accent, each of its accent roles moved in lightness
    until every pair it is part of holds. The hue asked for is kept.

    A role with no version that reads keeps the look's own colour: legibility
    is not a preference.
    """
    look, notices = load(worn.slug), []  # type: Tuple[Dict, List[str]]
    accent, palette = accent.upper(), dict(worn.palette)
    lightness, chroma, hue = oklch.from_hex(accent)
    steps = sorted((0.2 + index * 0.01 for index in range(76)),
                   key=lambda step: abs(step - lightness))
    for role in look.get("engine", {}).get("tint", []):
        for candidate in [accent] + [oklch.to_hex((step, chroma, hue)) for step in steps]:
            if not any(role in pair[:2] for pair in too_close_pairs(
                    look, dict(palette, **{role: candidate}))):
                palette[role] = candidate
                break
        if palette[role] != accent:
            notices.append("accent %s -> %s as %s, to stay legible in the look %s"
                           % (accent, palette[role], role, worn.slug))
    return worn._replace(palette=palette), notices


# --------------------------------------------------------------------------
# Checking a look file
# --------------------------------------------------------------------------

def _roles(node: Any) -> List[str]:
    if isinstance(node, str):
        return [node]
    if isinstance(node, dict):
        return [role for value in node.values() for role in _roles(value)]
    if isinstance(node, list):
        return [role for value in node for role in _roles(value)]
    return []


def check(look: Dict) -> List[str]:
    """What is wrong with a look: its shape, then what a schema cannot say."""
    found = jsonschema.problems(look, schema(), look.get("slug", "look"))
    if found:
        return found
    slug, palette = look["slug"], look["palette"]
    used = [role for pair in look["contrast"] for role in pair[:2]]
    engine = look.get("engine")
    if engine:
        used += _roles(engine["colours"]) + _roles(engine["tones"]) + engine["tint"]
        used += [shadow["colour"] for shadow in [engine["flat"].get("title_shadow")] if shadow]
        found += ["%s.engine.type.%s: no bundled face %r" % (slug, name, face)
                  for name, face in engine["type"].items()
                  if face not in assets.LOOK_FONTS and face not in assets.FONT_ROLES]
    for name, knob in look["knobs"].items():
        try:
            if set_knob(name, knob, knob["default"])[1]:
                raise ValueError("the default is out of bounds")
        except ValueError as exc:
            found.append("%s.knobs.%s: %s" % (slug, name, exc))
        for option in knob.get("options", {}).values():
            used += list(option.get("set", {}))
            for pair, roles in option.get("when", {}).items():
                other, _, value = pair.partition("=")
                used += list(roles)
                if value not in look["knobs"].get(other, {}).get("options", {}):
                    found.append("%s.knobs.%s: %r names no option" % (slug, name, pair))
    found += ["%s: %r is not in the palette" % (slug, role)
              for role in sorted(set(used) - set(palette))]
    for name, value in look["variant"]["set"].items():
        try:
            set_knob(name, look["knobs"][name], value)
        except (KeyError, ValueError) as exc:
            found.append("%s.variant.%s: %s" % (slug, name, exc))
    if found:
        return found
    choices = [(name, list(knob["options"])) for name, knob in look["knobs"].items()
               if knob["type"] == "choice" and not knob.get("custom")]
    for values in itertools.product(*(options for _, options in choices)):
        knobs = dict({name: knob["default"] for name, knob in look["knobs"].items()},
                     **dict(zip((name for name, _ in choices), values)))
        found += ["%s with %s: %s" % (slug, dict(zip((n for n, _ in choices), values)), problem)
                  for problem in too_close(look, palette_of(look, knobs))]
    return found
