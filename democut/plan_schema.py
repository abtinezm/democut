"""The edit plan as a JSON Schema, for the model that has to write one.

Built from the constants the renderer checks against, so the two cannot drift.
The schema says what a plan looks like; :mod:`democut.plan` still has the last
word on what makes one renderable (a first scene that speaks, a call to action
at the end, no sentence shown twice).
"""

from __future__ import annotations

from typing import Any, Dict, List

from democut import (endcard, episode, lengths, looks, overlays, plan, platforms, presets, style, theme, voice,
                     web_assets)

SLUG = "^[a-z0-9][a-z0-9_-]{0,31}$"
DIALECT = "https://json-schema.org/draft/2020-12/schema"


def _object(properties: Dict[str, Any], required: List[str], description: str = "",
            **more) -> Dict[str, Any]:
    built = {"type": "object", "properties": properties, "required": required,
             "additionalProperties": False}  # type: Dict[str, Any]
    if description:
        built["description"] = description
    built.update(more)
    return built


def _text(description: str, limit: int = 0) -> Dict[str, Any]:
    built = {"type": "string", "description": description}  # type: Dict[str, Any]
    if limit:
        built["maxLength"] = limit
    return built


def _number(low: float, high: float, description: str) -> Dict[str, Any]:
    return {"type": "number", "minimum": low, "maximum": high, "description": description}


def _choice(values, description: str) -> Dict[str, Any]:
    return {"enum": list(values), "description": description}


def _many(kind: str) -> Dict[str, Any]:
    """One overlay, or a list of them."""
    one = {"$ref": "#/$defs/" + kind}
    return {"anyOf": [one, {"type": "array", "items": one}],
            "description": "One, or a list. " + _OVERLAYS[kind]}


_OVERLAYS = {
    "sticker": "A stamp such as AVANT or GRATUIT. At most %d per scene."
               % overlays.MAX_STICKERS_PER_SCENE,
    "emoji": "A 3D emoji used as a reaction. At most %d per scene."
             % overlays.MAX_EMOJI_PER_SCENE,
    "web_image": "A photo with a free licence, found by its query and credited in post.md. "
                 "For context only, never as proof. Fetched from the web while rendering.",
    "logo": "The logo of a tool the scene names.",
    "counter": "A number that counts up. It is a claim: source is required.",
}


def style_schema() -> Dict[str, Any]:
    """Every knob of every look. Which look has which, and its own bounds, is in
    list_styles: ``style.parse`` checks a value against the look it is for."""
    known = {slug: looks.load(slug) for slug in looks.available()}
    properties = {
        "look": _choice(known, "The art direction. " + " ".join(
            "%s: %s" % (slug, look["description"]) for slug, look in known.items())),
        "accent": {"type": "string",
                   "description": "%s, or #RRGGBB, on any look; %s. Adjusted until text in it "
                                  "reads." % (", ".join(style.ACCENTS), "; ".join(
                                      "%s has %s" % (slug, ", ".join(look["knobs"]["accent"]
                                                                     ["options"]))
                                      for slug, look in known.items()
                                      if "accent" in look["knobs"] and slug != looks.HOUSE))},
    }  # type: Dict[str, Any]
    for knob in style.ALL_KNOBS:
        if knob != "accent":
            properties[knob] = _look_knob(knob, known)
    return _object(properties, [], "The look and its knobs. Leave out what should not change: a "
                                   "plan without a look wears %s." % looks.DEFAULT)


def _look_knob(name: str, known: Dict[str, Dict]) -> Dict[str, Any]:
    """One knob, over all the looks that have it."""
    choices, ranges, about = [], [], []  # type: List[str], List[Dict], List[str]
    for slug, look in known.items():
        knob = look["knobs"].get(name)
        if knob:
            about.append("%s: %s" % (slug, looks.expected(knob)))
            if knob["type"] == "range":
                ranges.append(knob)
            choices += [value for value in knob.get("options", {}) if value not in choices]
    if ranges:
        choices += [value for value in looks.PORTABLE.get(name, ()) if value not in choices]
    kinds = []  # type: List[Dict[str, Any]]
    if choices:
        kinds.append({"enum": choices})
    if ranges:
        # No bounds here: a value past them is brought back and reported.
        kinds.append({"type": "number"})
    built = dict(kinds[0]) if len(kinds) == 1 else {"anyOf": kinds}  # type: Dict[str, Any]
    built["description"] = "; ".join(about)
    return built


def _overlay_defs() -> Dict[str, Any]:
    common = {
        "at": _number(0, 60, "seconds into the scene"),
        "for": _number(0.4, 30, "seconds on screen"),
        "slot": _choice(overlays.SLOTS + (overlays.MASK_SLOT,),
                        "where; the free place that hides least is found when left out"),
    }

    def overlay(properties: Dict[str, Any], required: List[str], shorthand: str) -> Dict:
        return {"anyOf": [{"type": "string", "description": "short for {%s}" % shorthand},
                          _object(dict(properties, **common), required)]}

    return {
        "sticker": overlay({
            "text": _text("one to three words", overlays.MAX_STICKER_CHARS),
            "tone": _choice(theme.STICKER_TONES, "colour"),
            "shape": _choice(theme.STICKER_SHAPES, "shape")}, ["text"], "text"),
        "emoji": overlay({"name": _choice(sorted(web_assets.EMOJI), "which one")},
                         ["name"], "name"),
        "web_image": overlay({
            "query": _text("two or three plain English words", 100),
            "page": _text("instead of a query: the https page of the product whose own picture is shown", 300),
            "mode": _choice(overlays.IMAGE_MODES, "insert is a flash, photo a print on the "
                                                  "table, background the whole scene, cutout an icon alone"),
            "text": _text("a word stamped on it", 28),
            "pick": {"type": ["integer", "string"],
                     "description": "a result number, or an image id from assets.json"},
            "provider": _choice(overlays.PROVIDERS, "auto needs no key"),
            "align": _choice(overlays.IMAGE_ALIGN, "which side survives the vertical crop")},
            [], "query"),
        "logo": overlay({"name": _text("Simple Icons slug, such as github", 40),
                         "label": _text("shown under it", 24)}, ["name"], "name"),
        "counter": _object(dict({
            "value": _number(0, 10 ** 9, "where it stops"),
            "from": _number(0, 10 ** 9, "where it starts"),
            "prefix": _text("before the number", 4), "suffix": _text("after it", 6),
            "label": _text("what is counted", 28),
            "source": _text("the file or timecode the number comes from", 200)}, **common),
            ["value", "source"]),
    }


def _scene_defs() -> Dict[str, Any]:
    rect = {"$ref": "#/$defs/rect"}
    time = {"$ref": "#/$defs/timecode"}
    source = {"type": "string", "minLength": 1,
              "description": "the id of a project input (outside a project: a file path)"}
    masks = {"type": "array", "items": rect,
             "description": "private areas to hide: names, addresses, keys, balances"}
    common = {
        "id": {"type": "string", "pattern": SLUG, "description": "unique, lowercase"},
        "voice": _text("What is said over the scene, in the video's language. Short spoken "
                       "sentences. It becomes the captions, so never repeat it on screen.",
                       plan.MAX_VOICE_CHARS),
        "evidence": {"type": "string", "minLength": 1,
                     "description": "What backs this scene: an input and timecode "
                                    "(demo 00:03-00:07) or a line of a source "
                                    "(README.md#L12). Write 'framing, no factual claim' when "
                                    "nothing checkable is said."},
        "label": _text("small tag above the scene"),
        "min_duration": _number(0, plan.MAX_SCENE_SECONDS, "seconds"),
        "max_duration": {"type": "number", "exclusiveMinimum": 0,
                         "maximum": plan.MAX_SCENE_SECONDS, "description": "seconds"},
        "tail": _number(0, 2, "silence after the voice, %g by default" % plan.DEFAULT_TAIL),
        "push_in": _number(0, 0.3, "how far the slow zoom travels; 0 for none"),
        "note": _text("for the people editing the plan; never shown"),
    }  # type: Dict[str, Any]
    for kind in overlays.KINDS:
        common[kind] = _many(kind)
    headline = {
        "headline": _text("One short line above the proof. *one* word may be marked with "
                          "stars to be set in the accent face.", plan.MAX_HEADLINE_CHARS + 2),
        "headline_accent": _text("the accent word, instead of stars")}
    title = {
        "title": {"type": "string", "minLength": 1,
                  "description": "a few words, one of them may be *marked*"},
        "title_accent": _text("the accent word, instead of stars"),
        "subtitle": _text("a second, smaller line; on a cta, the command to run")}

    def scene(kind: str, description: str, properties: Dict[str, Any],
              required: List[str]) -> Dict[str, Any]:
        return _object(dict({"type": {"const": kind}}, **dict(common, **properties)),
                       ["id", "type", "evidence"] + required, description)

    return {
        "title": scene("title", "Words alone. Use at most one or two.", title, ["title"]),
        "cta": scene("cta", "The end card. Always the last scene.", title, ["title"]),
        "capture": scene("capture", "A piece of a recording: the strongest proof.", dict({
            "source": source, "in": time, "out": time,
            "fit": _choice(("contain", "fill", "whole"),
                           "leave out: a wide recording is then followed where things happen. "
                           "fill: crop its sides. whole: all of it, however small"),
            "focus": dict(rect, description="the area that must fill the frame, in source "
                                            "pixels; not with zoom, fit contain or whole"),
            "zoom": dict(rect, description="crop to this area; not with focus"),
            "masks": masks,
            "clicks": {"type": "array", "description": "where the pointer clicked",
                       "items": _object({
                           "at": dict(time, description="seconds into the scene"),
                           "x": {"type": "number", "minimum": 0},
                           "y": {"type": "number", "minimum": 0}}, ["at", "x", "y"])}},
            **headline), ["source", "in", "out"]),
        "terminal": scene("terminal", "Command lines, typed on screen. Only real commands "
                                      "and real output.", dict({
            "lines": {"type": "array", "minItems": 1, "maxItems": 14, "items": {"anyOf": [
                {"type": "string", "description": "a line of output"},
                _object({"text": {"type": "string"},
                         "at": dict(time, description="seconds into the scene"),
                         "kind": _choice(("command", "output", "result"),
                                         "result is the line that matters")}, ["text"])]}}},
            **headline), ["lines"]),
        "artifact": scene("artifact", "A picture: a screenshot, a document, an export.", dict({
            "source": source, "caption": _text("what it is"),
            "fit": _choice(("whole",), "all of a wide or tall picture, however small; leave out "
                                       "to move in on what is written"),
            "focus": dict(rect, description="the area to move in on, in source pixels")},
            **headline), ["source"]),
        "split": scene("split", "Before and after, one above the other.", dict({
            "panels": {"type": "array", "minItems": 2, "maxItems": 2, "items": _object({
                "source": source, "at": dict(time, description="which frame of a recording"),
                "label": _text("such as AVANT, APRÈS"),
                "fit": _choice(("contain", "fill"), "fill by default"),
                "focus": rect, "masks": masks}, ["source"])}},
            **headline), ["panels"]),
    }


def schema() -> Dict[str, Any]:
    """The whole plan. The same object every time; do not change it."""
    global _BUILT
    if _BUILT is None:
        _BUILT = _build()
    return _BUILT


_BUILT = None


def _build() -> Dict[str, Any]:
    scenes = _scene_defs()
    # if/then rather than oneOf: a mistake in a capture is explained as such.
    scene = {
        "type": "object", "required": ["type"],
        "properties": {"type": _choice(plan.SCENE_TYPES, "what the scene shows")},
        "allOf": [{"if": {"properties": {"type": {"const": kind}}, "required": ["type"]},
                   "then": {"$ref": "#/$defs/" + kind}} for kind in plan.SCENE_TYPES]}
    defs = {
        "timecode": {"type": ["string", "number"], "minimum": 0,
                     "pattern": r"^((\d+:)?[0-5]?\d:)?[0-5]?\d([.,]\d{1,3})?$",
                     "description": "HH:MM:SS.mmm, MM:SS.mmm, or seconds"},
        "rect": _object({key: {"type": "number", "minimum": 0} for key in "xywh"},
                        list("xywh")),
        "scene": scene}  # type: Dict[str, Any]
    defs.update(scenes)
    defs.update(_overlay_defs())
    return {
        "$schema": DIALECT, "title": "DemoCut edit plan",
        "description": "A vertical video as a list of typed scenes. The first scene speaks and "
                       "hooks in under %g seconds, something real is on screen before %g "
                       "seconds, the last scene is a cta, and the whole lasts 20 to 35 "
                       "seconds, 60 to 75 for a long version." % (plan.MAX_HOOK_END, plan.MAX_PROOF_START),
        "type": "object", "required": ["version", "scenes"], "additionalProperties": False,
        "properties": {
            "version": {"const": 1},
            "project": {"type": "string", "pattern": SLUG},
            "language": {"type": "string", "pattern": "^[a-z]{2}(-[A-Za-z]{2})?$",
                         "description": "of the voice and the captions: fr, en..."},
            "preset": _choice(presets.available(), "house layout, democut by default"),
            "repo": _text("name shown on the end card", 48),
            "keyword": _text("one to four words somebody types to find this video: said aloud, "
                             "shown on screen and written in each caption",
                             platforms.MAX_KEYWORD),
            "source_label": _text("stamped on every frame, such as DÉMO SYNTHÉTIQUE"),
            "voice": _object({
                "engine": _choice(voice.ENGINES, "auto unless the user asked for one"),
                "name": _text("a voice of that engine"),
                "rate": {"type": "integer", "minimum": 100, "maximum": 300},
                "speed": {"type": ["number", "null"], "minimum": plan.MIN_VOICE_SPEED,
                          "maximum": plan.MAX_VOICE_SPEED},
                "file": {"type": ["string", "null"],
                         "description": "an audio input: the user's own take of the script"},
                "dir": {"type": ["string", "null"],
                        "description": "outside a project only: one recording per scene"}}, []),
            "music": {"anyOf": [{"type": "null"}, _object({
                "file": {"type": "string", "description": "an audio input"},
                "licence": _choice(("CC0", "CC0 1.0", "CC0-1.0"), "nothing else is accepted"),
                "title": {"type": "string", "minLength": 1},
                "source": {"type": "string", "minLength": 1,
                           "description": "where it was published"},
                "gain_db": _number(-20, 6, "level")},
                ["file", "licence", "title", "source"])]},
            "post": _object({
                "captions": {"type": "array", "minItems": 3, "maxItems": 3,
                             "items": {"type": "string", "minLength": 1},
                             "description": "three texts to choose from"},
                "hashtags": {"type": "array", "minItems": 5, "maxItems": 5,
                             "items": {"type": "string", "pattern": r"^#\w+$"}},
                "title": _text("the YouTube Shorts title, with the keyword first",
                               platforms.MAX_POST_TITLE),
                "pinned_comment": {"type": "string", "minLength": 1},
                "promotes": _choice(platforms.PROMOTES,
                                    "outside a project only: update_project says it there"),
                "credit": {"type": "boolean", "description":
                           "outside a project only, set_signature says it there: true adds a line "
                           "that names DemoCut to the texts"}}, [],
                "What to paste around the video."),
            "end_card": _object({
                "signature": _choice(endcard.SIGNATURES,
                                     "whose mark ends the video: DemoCut's, none, or a brand's"),
                "name": _text("the brand", endcard.MAX_NAME),
                "logo": {"type": ["string", "null"],
                         "description": "outside a project only: a PNG, JPG or WebP file"},
                "link": {"type": ["string", "null"], "maxLength": endcard.MAX_LINK,
                         "description": "null for « Lien en bio », empty for none"}}, [],
                "Outside a project only: a project takes it from its client or its settings."),
            "episode": _object({
                "series": _text("the name of the series", episode.MAX_NAME),
                "number": {"type": "integer", "minimum": 1, "maximum": episode.MAX_NUMBER}},
                ["number"], "Outside a project only: a project knows its series."),
            "length": _choice(lengths.NAMES, "Outside a project only: a project knows whether it "
                                             "is the long version."),
            "style": style_schema(),
            "scenes": {"type": "array", "minItems": 1, "maxItems": 20,
                       "items": {"$ref": "#/$defs/scene"}},
            "hook_variants": {"type": "array", "minItems": 1, "maxItems": 6,
                              "items": {"$ref": "#/$defs/scene"},
                              "description": "other openings, to compare"},
            "_comment": {"type": ["array", "string"]},
        },
        "$defs": defs,
    }
