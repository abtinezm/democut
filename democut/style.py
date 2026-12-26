"""The few things a user may change about the look, and how far they may go.

A style is a flat object: ``look`` names one of the art directions in
``democut/looks``, the other keys are knobs *that look* declares, each with a
short list of values or a range. What a look keeps fixed, and the safe zones,
the proof size and the caption floor of every look, have no knob at all.

The house look, ``salle-de-montage``, is the seven knobs of ``KNOBS`` applied to
a preset (``docs/IDENTITY.md``); the functions under "Colour" are its own.

A style comes from three places, the first one that sets a knob winning: the
command line, the plan's ``style`` object, then ``democut.style.json``. It is
applied after the brand, so both engines read the result as they would read any
preset. A plan that names no look wears the default one, unless it sets
something only the house look has.
"""

from __future__ import annotations

import copy
import json
import math
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

from democut import assets, captions, fontmetrics, looks, oklch
from democut import platform_support as plat, presets, theme

PROJECT_FILE = "democut.style.json"

ACCENTS = theme.IDENTITY["accents"]  # type: Dict[str, str]
# What people call them, accepted beside the short names.
ALIASES = {"signal cyan": "signal", "cyan": "signal", "uv violet": "uv", "violet": "uv",
           "flash pink": "flash", "pink": "flash", "safety orange": "orange",
           "sun yellow": "sun", "yellow": "sun"}

BASE_PRESETS = {"ink": "democut", "paper": "light"}
# Three pairings of the bundled faces: what titles, their one accent word and
# the FFmpeg engine's captions are set in. The motion engine's captions, stamps
# and labels are Bricolage in all three.
TYPES = {
    "maison": {"title": "display", "accent": "accent"},
    "brut": {"title": "display", "accent": "display"},
    "editorial": {"title": "accent", "accent": "accent"},
}
# How often something happens, how hard it hits, how loud it is. ``strength``
# never passes 1: the identity's impact shake is 4 px at most. A cut is always
# the most common way from one scene to the next.
ENERGIES = {
    "calme": {"strength": 0.7, "interval": 1.4, "sfx_gain_db": -2.0, "stickers": "peu",
              "transitions": ["cut", "cut", "zoom-punch", "cut"], "transition_frames": 14},
    "normal": {"strength": 1.0, "interval": 1.1, "sfx_gain_db": 0.0, "stickers": "beaucoup",
               "transitions": ["cut", "zoom-punch", "cut", "whip-pan"],
               "transition_frames": 12},
    "punchy": {"strength": 1.0, "interval": 0.8, "sfx_gain_db": 2.0, "stickers": "beaucoup",
               "transitions": ["cut", "whip-pan", "cut", "zoom-punch"],
               "transition_frames": 10},
}
CAPTIONS = ("surligne", "souligne", "couleur")
# How many stickers and emoji a scene keeps; None is all the plan asks for.
STICKERS = {"off": 0, "peu": 1, "beaucoup": None}  # type: Dict[str, Optional[int]]
MAX_GRAIN = 0.12

CHOICES = {"base": tuple(BASE_PRESETS), "type": tuple(TYPES), "energy": tuple(ENERGIES),
           "captions": CAPTIONS, "stickers": tuple(STICKERS)}
KNOBS = ("accent", "base", "type", "energy", "captions", "stickers", "grain")
DEFAULTS = {"accent": "volt", "base": "ink", "type": "maison", "energy": "normal",
            "captions": "surligne", "stickers": "beaucoup", "grain": 0.05}

# Every knob of every look: what a style may contain before its look is known.
ALL_KNOBS = tuple(KNOBS) + tuple(sorted(
    {name for slug in looks.available() for name in looks.load(slug)["knobs"]} - set(KNOBS)))

FLAT_CAPTION_WIDTH = 900    # px, the widest caption line the FFmpeg engine draws
FLAT_TITLE_SIZE = 150       # px, its largest title in a look

ACCENT_CONTRAST = 7.0       # the accent as type or a thin stroke, against its base
TEXT_CONTRAST = 4.5         # whatever is written on the accent or the alert
# Less chroma than this reads as a tinted grey. Dark cyans have little to give,
# hence the lower floor on paper.
CHROMA_FLOOR = {"ink": 0.09, "paper": 0.07}
# What an adjusted accent aims for: never muddy, never neon.
CHROMA = (0.14, 0.27)
# Past these an accent is white on ink, or black on paper.
LIGHTNESS = {"ink": (0.45, 0.95), "paper": (0.32, 0.75)}
# A printed area has no base to read against, only its own text to carry.
FILL_LIGHTNESS = (0.5, 0.95)
FILL_CHROMA_FLOOR = 0.09
NEUTRAL = 0.04              # less chroma than this is a grey: the house accent stays
ALERT_HUE_GAP = 50.0

_HEX = re.compile(r"#?([0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})$")


class StyleError(ValueError):
    def __init__(self, problems: Sequence[str]):
        self.problems = list(problems)
        super(StyleError, self).__init__("style rejected:\n  - " + "\n  - ".join(problems))


# --------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------

def _accent(value: Any) -> Optional[str]:
    """A curated name or ``#RRGGBB``; None when it is neither."""
    if not isinstance(value, str):
        return None
    name = " ".join(value.lower().replace("-", " ").replace("_", " ").split())
    name = ALIASES.get(name, name)
    if name in ACCENTS:
        return name
    match = _HEX.match(value.strip())
    if not match:
        return None
    digits = match.group(1).upper()
    return "#" + (digits if len(digits) == 6 else "".join(2 * digit for digit in digits))


def look_name(value: Any) -> Optional[str]:
    """``Riso Zine`` or ``riso_zine`` as ``riso-zine``; None when there is no such look."""
    if not isinstance(value, str):
        return None
    slug = "-".join(value.lower().replace("_", " ").replace("-", " ").split())
    return slug if slug in looks.available() else None


def _number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and (not isinstance(value, float) or math.isfinite(value)))


def _house_value(key: str, value: Any, notices: List[str]) -> Any:
    """A value of the house look, or ``ValueError``."""
    if key == "accent":
        accent = _accent(value)
        if accent is None:
            raise ValueError("expected %s or #RRGGBB, got %r" % (", ".join(ACCENTS), value))
        return accent
    if key == "grain":
        if not _number(value):
            raise ValueError("expected 0 to %.2f, got %r" % (MAX_GRAIN, value))
        kept = float(min(MAX_GRAIN, max(0.0, value)))
        if kept != value:
            notices.append("grain %s -> %g (0-%g)" % (str(value), kept, MAX_GRAIN))
        return kept
    knob = looks.load(looks.HOUSE)["knobs"][key]
    try:
        return looks.set_knob(key, knob, value)[0]
    except ValueError:
        raise ValueError("expected one of %s, got %r" % (", ".join(CHOICES[key]), value))


def _look_value(look: Dict, key: str, value: Any, notices: List[str]) -> Any:
    """A value of any other look. ``accent`` may be a free colour on all of them."""
    knob = look["knobs"].get(key)
    if key == "accent" and not (knob and isinstance(value, str) and value in knob["options"]):
        accent = _accent(value)
        if accent is None:
            raise ValueError("expected %s#RRGGBB, got %r" % (
                looks.expected(knob) + " or " if knob else "", value))
        return accent
    kept, notice = looks.set_knob(key, knob, value)
    if notice:
        notices.append(notice)
    return kept


def _any_value(key: str, value: Any, notices: List[str]) -> Any:
    """A value at least one look knows, for a style that does not name its look."""
    if key == "accent" and _accent(value):
        return _accent(value)
    ranges, expected = [], []  # type: List[Dict], List[str]
    for slug in looks.available():
        knob = looks.load(slug)["knobs"].get(key)
        if knob is None:
            continue
        if knob["type"] == "range" and _number(value):
            ranges.append(knob)
            continue
        try:
            return value if looks.set_knob(key, knob, value)[0] is not None else None
        except ValueError:
            expected.append(looks.expected(knob))
    if not ranges:
        raise ValueError("expected %s, got %r" % (" | ".join(dict.fromkeys(expected)), value))
    low, high = min(knob["min"] for knob in ranges), max(knob["max"] for knob in ranges)
    kept = min(high, max(low, value))
    if kept != value:
        notices.append("%s %s -> %g (%g-%g)" % (key, str(value), kept, low, high))
    return kept


def parse(raw: Any, problems: List[str], notices: Optional[List[str]] = None,
          where: str = "style") -> Dict[str, Any]:
    """The knobs ``raw`` sets, checked against its look, or against every look
    when it names none. Mistakes go to ``problems`` by name."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        problems.append("%s: expected an object" % where)
        return {}
    said = notices if notices is not None else []
    kept = {}  # type: Dict[str, Any]
    look, allowed = None, ALL_KNOBS  # type: Optional[Dict], Sequence[str]
    if raw.get("look") is not None:
        slug = look_name(raw["look"])
        if slug is None:
            problems.append("%s.look: expected one of %s, got %r"
                            % (where, ", ".join(looks.available()), raw["look"]))
        else:
            kept["look"] = slug
            look = looks.load(slug)
            allowed = [name for name in look["knobs"]]
            if "accent" not in allowed:
                allowed.append("accent")
    for key, value in raw.items():
        if key == "look":
            continue
        if key not in allowed:
            problems.append("%s.%s: not something %s can change (only %s)" % (
                where, key, "the look %s" % look["slug"] if look else "a style",
                ", ".join(["look"] + list(allowed))))
            continue
        try:
            if look is None:
                kept[key] = _any_value(key, value, said)
            elif look["slug"] == looks.HOUSE:
                kept[key] = _house_value(key, value, said)
            else:
                kept[key] = _look_value(look, key, value, said)
        except ValueError as exc:
            problems.append("%s.%s: %s" % (where, key, exc))
    return kept


def project_file(directories: Sequence) -> Optional[Path]:
    """The first ``democut.style.json`` found: beside the plan, then here."""
    for directory in directories:
        path = Path(directory) / PROJECT_FILE
        if path.is_file():
            return path
    return None


def load_project(path, notices: Optional[List[str]] = None) -> Dict[str, Any]:
    """Read a project file. Notepad's byte-order mark is not a mistake."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise StyleError(["%s: %s" % (path, exc)])
    problems = []  # type: List[str]
    kept = parse(raw, problems, notices, PROJECT_FILE)
    if problems:
        raise StyleError(problems)
    return kept


def write_project(directory, values: Dict[str, Any], force: bool = False) -> Path:
    path = Path(directory) / PROJECT_FILE
    if path.exists() and not force:
        raise StyleError(["%s already exists (--force to replace it)" % path])
    path.parent.mkdir(parents=True, exist_ok=True)
    plat.write_text(path, json.dumps(complete(values), indent=2, ensure_ascii=False) + "\n")
    return path


def merge(*layers: Dict[str, Any]) -> Dict[str, Any]:
    """Knob by knob, the first layer that sets one wins.

    A layer made for another look than the winning one keeps only what means
    the same everywhere: a bounded grain or an accent of one look is noise in
    the next.
    """
    layers = tuple(layer or {} for layer in layers)
    look = next((layer["look"] for layer in layers if layer.get("look")), None)
    merged = {}  # type: Dict[str, Any]
    for layer in reversed(layers):
        other = layer.get("look") not in (None, look)
        merged.update({key: value for key, value in layer.items()
                       if not other or key in looks.PORTABLE})
    if look:
        merged["look"] = look
    return {key: merged[key] for key in ("look",) + ALL_KNOBS if key in merged}


# --------------------------------------------------------------------------
# The look
# --------------------------------------------------------------------------

def only_house(style: Dict[str, Any]) -> List[str]:
    """The keys of a style that mean something on the house look alone."""
    return [key for key, value in style.items() if key in ("type", "captions")
            or key == "base" and value in BASE_PRESETS]


def resolve(style: Dict[str, Any], preset: str = presets.DEFAULT) -> Tuple[str, List[str]]:
    """The look a style wears, and why when it did not say so itself.

    Files written before the looks existed keep the look they were written for.
    """
    if style.get("look"):
        return style["look"], []
    known = only_house(style)
    if known:
        return looks.HOUSE, ["%s: only the look %s has it, so that is the look (`look` chooses "
                             "another)" % (", ".join(known), looks.HOUSE)]
    return (looks.DEFAULT if preset == presets.DEFAULT else looks.HOUSE), []


def _spelled(knob: Optional[Dict], value: Any) -> Any:
    """``cyan`` was read as the house accent ``signal``; a look may have its own cyan."""
    if knob and knob["type"] == "choice" and isinstance(value, str) and value not in knob["options"]:
        for alias, name in ALIASES.items():
            if name == value and alias in knob["options"]:
                return alias
    return value


def wear(slug: str, style: Dict[str, Any]) -> Tuple[looks.Worn, List[str]]:
    """Any look but the house's, with a style: its knobs, then a free accent."""
    knobs = looks.load(slug)["knobs"]
    values = {key: _spelled(knobs.get(key), value) for key, value in style.items()
              if key != "look"}
    accent = values.get("accent")
    free = None
    if isinstance(accent, str) and accent not in knobs.get("accent", {}).get("options", {}):
        free = _accent(accent)
        if free:
            values.pop("accent")
    worn, notices = looks.wear(slug, values)
    if free:
        worn, moved = looks.tinted(worn, ACCENTS.get(free, free))
        worn = worn._replace(knobs=dict(worn.knobs, accent=free))
        notices += moved
    return worn, notices


def complete(style: Dict[str, Any], preset: str = presets.DEFAULT) -> Dict[str, Any]:
    """The look and every knob it has, the ones left alone included."""
    slug = resolve(style, preset)[0]
    if slug != looks.HOUSE:
        return dict({"look": slug}, **wear(slug, style)[0].knobs)
    known = {key: value for key, value in style.items() if key in KNOBS}
    own = {name: base for base, name in BASE_PRESETS.items()}
    merged = dict(DEFAULTS, base=own.get(preset, DEFAULTS["base"]))
    merged.update(known)
    if "energy" in known and "stickers" not in known:
        merged["stickers"] = ENERGIES[known["energy"]]["stickers"]
    return dict({"look": slug}, **{key: merged[key] for key in KNOBS})


def shades(style: Dict[str, Any], preset: str = presets.DEFAULT) -> Dict[str, str]:
    """The ground and the colour a style ends up with: what a page around it wears."""
    known = complete(style, preset)
    slug = known.pop("look")
    if slug == looks.HOUSE:
        return {"ground": base_colour(known["base"]), "accent": accent_for(known["accent"]).fill}
    ground, accent = looks.shades(looks.load(slug), wear(slug, known)[0].palette)[:2]
    return {"ground": ground, "accent": accent}


# What a look decides on top of the default preset's measures. The window is
# 65.1 % of the frame height, so captions up to 132 px fit under it.
LOOK_WINDOW = {"x": 40, "y": 150, "w": 910, "h": 1250, "radius": 0, "chrome": 0, "border": 0}
LOOK_CAPTION_TOP, LOOK_CAPTION_HEIGHT = 1404, 132


def dress(preset: Dict[str, Any], style: Dict[str, Any], brand_accent: Optional[str] = None
          ) -> Tuple[Dict[str, Any], List[str]]:
    """``preset`` in the look the style asks for, and what had to be adjusted."""
    slug, notices = resolve(style, preset["name"])
    if slug == looks.HOUSE:
        kept, said = {}, []  # type: Dict[str, Any], List[str]
        for key, value in style.items():
            if key == "look":
                continue
            try:
                kept[key] = _house_value(key, value, said)
            except (KeyError, ValueError):
                said.append("%s: the look %s has no such knob or value, left out" % (key, slug))
        worn, more = apply_to_preset(preset, kept)
        return worn, notices + said + more
    if brand_accent and "accent" not in style:
        style = dict(style, accent=brand_accent)
    chosen, more = wear(slug, style)
    return _put_on(presets.load(presets.DEFAULT), chosen), notices + more


def _flat(engine: Dict[str, Any], palette: Dict[str, str]) -> Dict[str, Any]:
    """The look's flat version, for the FFmpeg engine, with its colours resolved."""
    flat = copy.deepcopy(engine["flat"])
    if "title_shadow" in flat:
        flat["title_shadow"]["colour"] = palette[flat["title_shadow"]["colour"]]
    flat["title_size"] = min(FLAT_TITLE_SIZE, engine["title"]["size"])
    flat["title"], flat["end"] = engine["grounds"]["title"], engine["grounds"]["cta"]
    return flat


def _put_on(preset: Dict[str, Any], worn: looks.Worn) -> Dict[str, Any]:
    """The default preset with a look's palette, faces, caption and pace."""
    look = looks.load(worn.slug)
    engine, palette, knobs = look["engine"], worn.palette, worn.knobs
    colours, motion = preset["colours"], preset["motion"]
    colours.update({name: looks.colour(palette, role)
                    for name, role in engine["colours"].items()})
    colours["accent_fill"] = colours["accent"]
    colours["accent_text"] = palette[engine["tones"]["ink"]["word"]]
    faces, caption = engine["type"], engine["caption"]
    preset["type"] = {"title": faces["title"], "accent": faces["accent"]}

    # The FFmpeg engine wraps captions for Barlow: a wider face is set smaller,
    # and shorter once it cannot shrink any more.
    upper = bool(caption.get("upper", engine.get("upper")))
    sample = "Une ligne que tout le monde peut lire"
    house = fontmetrics.text_width(sample, "sans_bold", 100)
    wide = fontmetrics.text_width(sample.upper() if upper else sample, faces["caption"], 100)
    size = int(max(64, min(84, preset["caption"]["size"] * house / wide)))
    active = palette.get("caption_active", palette.get("accent"))
    preset["caption"].update({
        "family": assets.font_family(faces["caption"]),
        "size": size, "bold": False, "upper": upper, "align": engine["flat"]["align"],
        "max_chars": min(captions.MAX_CHARS_PER_LINE,
                         int(FLAT_CAPTION_WIDTH / (wide / len(sample) * size / 100.0))),
        "active": active if theme.contrast(active, palette["caption_plate"]) >= 4.5 else None,
        "colour": palette["caption_ink"], "box_colour": palette["caption_plate"],
        "box_alpha": 0})

    energy = float(knobs["energy"])
    gain = max(-2.0, min(2.0, (energy - 1.0) * 6.0))
    motion.update({
        "energy": min(1.3, energy), "event_interval": max(0.8, min(1.4, 1.1 / energy)),
        "sfx_gain_db": round(gain, 2), "sfx": engine["sfx"],
        "transitions": list(engine["transitions"]),
        "transition_frames": int(round(max(8, min(14, 12 / energy)))),
        "stickers": int(knobs["stickers"]), "grain": float(knobs.get("grain", 0.0)),
        "stage_tones": list(engine["grounds"]["stage"]),
        "title_tone": engine["grounds"]["title"], "cta_tone": engine["grounds"]["cta"],
        "window": dict(LOOK_WINDOW),
    })
    motion["caption"].update({
        "top": LOOK_CAPTION_TOP, "line_height": LOOK_CAPTION_HEIGHT, "size": caption["size"],
        "min_size": caption["min_size"], "max_chars": caption["max_chars"],
        "style": caption["style"]})
    motion["title"].update(engine["title"])
    motion["headline"].update({"size": min(120, engine["title"]["size"]), "padding_x": 0,
                               "padding_y": 0})
    terminal = engine.get("terminal")
    if terminal:
        motion["terminal"].update({"mono_advance": terminal["advance"],
                                   "min_font_size": terminal["min"],
                                   "max_font_size": terminal["max"]})
        preset["terminal"]["mono_advance"] = terminal["advance"]
    preset["look"] = {
        "slug": worn.slug, "name": look["name"], "palette": palette, "knobs": knobs,
        "faces": dict(faces),
        "tones": {name: {key: (palette[role] if isinstance(role, str)
                               else {part: palette[of] for part, of in role.items()})
                         for key, role in tone.items()}
                  for name, tone in engine["tones"].items()},
        "tracking": engine["tracking"], "leading": engine["title"]["leading"],
        "upper": bool(engine.get("upper")),
        "caption_upper": upper, "flat": _flat(engine, palette), "reach": engine["reach"],
        "word_padding": caption["word_padding"], "word_gap": caption["word_gap"],
    }
    return preset


# --------------------------------------------------------------------------
# Colour
# --------------------------------------------------------------------------

def base_colour(base: str) -> str:
    return theme.PALETTE[base]


def is_neutral(colour: str) -> bool:
    """A grey, a black or a white: it has no hue worth keeping."""
    return oklch.from_hex(colour)[1] < NEUTRAL


def _nearest(colour: str, limits: Tuple[float, float], fits: Callable[[str], bool]) -> str:
    """``colour`` as it is when it fits, else its nearest that does.

    The hue is kept. Lightness moves as little as it can; chroma only changes to
    leave the greys, or because sRGB has no such colour at that lightness. A
    colour with no hue gives way to the house accent.
    """
    if is_neutral(colour):
        colour = theme.PALETTE["volt"]
    lightness, chroma, hue = oklch.from_hex(colour)
    low, high = limits
    wanted = min(CHROMA[1], max(CHROMA[0], chroma))
    # Eight bits per channel round a lightness by a little: do not adjust that twice.
    if low - 0.003 <= lightness <= high + 0.003 and fits(colour):
        return colour
    steps = [low + index * 0.005 for index in range(int((high - low) / 0.005) + 1)]
    for step in sorted(steps, key=lambda value: abs(value - lightness)):
        candidate = oklch.to_hex((step, wanted, hue))
        if fits(candidate):
            return candidate
    raise AssertionError("no accent at hue %.0f" % hue)  # pragma: no cover


def adjust_accent(colour: str, base: str) -> str:
    """The accent as type, rules and thin strokes drawn straight on ``base``."""
    return _nearest(colour, LIGHTNESS[base], lambda candidate: (
        theme.contrast(candidate, base_colour(base)) >= ACCENT_CONTRAST
        and oklch.from_hex(candidate)[1] >= CHROMA_FLOOR[base]))


def fill_accent(colour: str) -> str:
    """The accent as a printed area: vivid on any base, since what is written
    on it is ink or paper, whichever reads."""
    return _nearest(colour, FILL_LIGHTNESS, lambda candidate: (
        theme.contrast(candidate, theme.ink_on(candidate)) >= TEXT_CONTRAST
        and oklch.from_hex(candidate)[1] >= FILL_CHROMA_FLOOR))


def alert_for(accent: str) -> str:
    """Tomato, unless the accent is so close to it that before looks like after."""
    tomato = theme.PALETTE["tomato"]
    gap = oklch.hue_distance(oklch.from_hex(accent)[2], oklch.from_hex(tomato)[2])
    return theme.IDENTITY["alert_partner"] if gap <= ALERT_HUE_GAP else tomato


def cut_line(colour: str, ground: str) -> str:
    """The line that slices the logo's C: ``colour``, moved until it shows on ``ground``."""
    return _nearest(colour, (0.2, 0.97), lambda candidate: (
        theme.contrast(candidate, ground) >= looks.CUT_CONTRAST))


class Accent(NamedTuple):
    """One accent, two roles: areas keep it vivid, type is moved until it reads.

    Type has a version per ground: a light base still has a dark HUD and terminal.
    """

    colour: str
    fill: str
    on_ink: str
    on_paper: str

    def text(self, base: str) -> str:
        return self.on_paper if base == "paper" else self.on_ink


def accent_for(value: str) -> Accent:
    colour = ACCENTS.get(value, value)
    if is_neutral(colour):
        colour = ACCENTS["volt"]
    return Accent(colour, fill_accent(colour),
                  adjust_accent(colour, "ink"), adjust_accent(colour, "paper"))


def accent_roles(colours: Dict[str, str]) -> Dict[str, str]:
    """``accent_fill`` and ``accent_text``; without a style both are the preset's accent."""
    return {role: colours.get(role, colours["accent"]) for role in ("accent_fill", "accent_text")}


def base_of(preset: Dict) -> str:
    return "ink" if theme.luminance(preset["colours"]["background"]) < 0.4 else "paper"


# --------------------------------------------------------------------------
# Applying
# --------------------------------------------------------------------------

def accent_notices(accent: str, base: str) -> List[str]:
    """What an accent becomes on that base, when it cannot stay what was asked."""
    chosen = accent_for(accent)
    notices = []  # type: List[str]
    named = "%s " % accent if accent in ACCENTS else ""
    if not named and is_neutral(accent):
        notices.append("%s est trop neutre : accent volt conservé" % accent)
        named = "volt "
    if chosen.text(base) != chosen.colour:
        notices.append("%s%s -> %s pour rester lisible en texte et filets sur la base %s"
                       % (named, chosen.colour, chosen.text(base), base))
    if chosen.fill != chosen.colour:
        notices.append("%s%s -> %s pour des aplats vifs et lisibles"
                       % (named, chosen.colour, chosen.fill))
    return notices


def apply_to_preset(preset: Dict[str, Any], style: Dict[str, Any]
                    ) -> Tuple[Dict[str, Any], List[str]]:
    """``preset`` wearing ``style``, and what had to be adjusted on the way."""
    notices = []  # type: List[str]
    if not style:
        return preset, notices
    result = copy.deepcopy(preset)
    colours, motion = result["colours"], result.get("motion", {})
    accent = style.get("accent") or colours["accent"]
    base = style.get("base")

    if base:
        # The two bases are the two house presets that already have one.
        source = presets.load(BASE_PRESETS[base])
        colours.update(source["colours"])
        for key in ("colour", "box_colour", "box_alpha"):
            result["caption"][key] = source["caption"][key]
        for key in ("stage_tones", "title_tone", "cta_tone"):
            motion[key] = source["motion"][key]
    if base or "accent" in style:
        base = base or base_of(result)
        chosen = accent_for(accent)
        colours["accent"] = chosen.colour
        colours["accent_fill"] = chosen.fill
        colours["accent_text"] = chosen.text(base)
        colours["accent_on_ink"] = colours["terminal_result"] = chosen.on_ink
        colours["accent_on_paper"] = chosen.on_paper
        colours["alert"] = alert_for(chosen.on_ink)
        notices += accent_notices(accent, base)

    if "type" in style:
        result["type"] = dict(TYPES[style["type"]])
        result["caption"]["family"] = assets.FONT_FAMILIES["label"]
    if "energy" in style:
        energy = ENERGIES[style["energy"]]
        motion.update({"energy": energy["strength"], "event_interval": energy["interval"],
                       "sfx_gain_db": energy["sfx_gain_db"],
                       "transitions": list(energy["transitions"]),
                       "transition_frames": energy["transition_frames"]})
        motion["stickers"] = energy["stickers"]
    if "stickers" in style:
        motion["stickers"] = style["stickers"]
    if "captions" in style:
        motion["caption"]["style"] = style["captions"]
    if "grain" in style:
        motion["grain"] = style["grain"]
    return result, notices


def format_looks() -> str:
    """Every look with its knobs, their values and their defaults."""
    lines = []  # type: List[str]
    for slug in looks.available():
        look = looks.load(slug)
        lines.append("%-17s %s%s" % (slug, look["description"],
                                     " (default)" if slug == looks.DEFAULT else ""))
        for name, knob in look["knobs"].items():
            lines.append("    %-16s %s   [%s]" % (
                name, looks.expected(knob).replace(", ", " | "), knob["default"]))
    lines += ["", "accent also takes a free #RRGGBB on every look: it is moved until it reads.",
              "energy takes calme | normal | punchy and stickers off | peu | beaucoup on every "
              "look."]
    return "\n".join(lines)


def format_list(colour: bool = False) -> str:
    """The looks, then the house accents with the colours they give."""
    def swatch(value: str) -> str:
        if not colour:
            return value.ljust(width)
        red, green, blue = (int(value[at:at + 2], 16) for at in (1, 3, 5))
        return "\x1b[48;2;%d;%d;%dm    \x1b[0m %s" % (red, green, blue, value)

    width = 12 if colour else 10
    row = "  %-8s " + "  ".join(["%s"] * 4)
    heads = ("on ink", "paper fill", "paper text", "before")
    lines = [format_looks(), "", "The accents of %s:" % looks.HOUSE,
             "accent    a name or #RRGGBB; fills stay vivid, text moves until it reads",
             (row % (("",) + tuple(head.ljust(width) for head in heads))).rstrip()]
    for name in ACCENTS:
        chosen = accent_for(name)
        lines.append((row % (name, swatch(chosen.on_ink), swatch(chosen.fill),
                             swatch(chosen.on_paper), swatch(alert_for(chosen.on_ink)))).rstrip())
    return "\n".join(lines)
