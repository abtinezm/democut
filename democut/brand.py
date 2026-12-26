"""Brand profile: a small, reusable override layered on top of a preset.

A brand profile is not a preset: it carries no layout or geometry, only a
colour palette, a default voice and an on-screen label that a team wants
every render to share, regardless of which preset (``democut``, ``studio``,
``terminal``, ``light``) a given plan picks. The same profile file is meant to be reused
across many plans.

A plan's own explicit choices always win: the brand only fills in defaults
the plan left unset (see ``EditPlan.explicit`` in ``plan.py``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from democut.voice import ENGINES as VOICE_ENGINES

ALLOWED_COLOUR_KEYS = (
    "background", "surface", "border", "accent", "alert", "text", "muted",
    "terminal_background", "terminal_text", "terminal_command", "terminal_result",
    "mask",
)


class BrandError(ValueError):
    pass


def load(path) -> Dict[str, Any]:
    """Read and validate a brand-profile JSON file."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BrandError("cannot read brand profile %s: %s" % (path, exc))
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise BrandError("%s is not valid JSON: %s" % (path, exc))
    if not isinstance(raw, dict):
        raise BrandError("%s: a brand profile must be a JSON object" % path)

    problems = []

    colours = raw.get("colours") or {}
    if not isinstance(colours, dict):
        problems.append("colours: expected an object")
        colours = {}
    else:
        for key, value in colours.items():
            if key not in ALLOWED_COLOUR_KEYS:
                problems.append(
                    "colours.%s: not a known colour (expected one of %s)"
                    % (key, ", ".join(ALLOWED_COLOUR_KEYS))
                )
            elif not isinstance(value, str) or not value.startswith("#") or len(value) != 7:
                problems.append("colours.%s: expected a #RRGGBB string, got %r" % (key, value))

    voice = raw.get("voice") or {}
    if not isinstance(voice, dict):
        problems.append("voice: expected an object with name/rate/engine")
        voice = {}
    else:
        if "name" in voice and not isinstance(voice["name"], str):
            problems.append("voice.name: expected a string")
        if "rate" in voice and (
            not isinstance(voice["rate"], int) or isinstance(voice["rate"], bool)
        ):
            problems.append("voice.rate: expected an integer")
        if "engine" in voice and voice["engine"] not in VOICE_ENGINES:
            problems.append("voice.engine: expected one of %s" % ", ".join(VOICE_ENGINES))

    source_label = raw.get("source_label")
    if source_label is not None and not isinstance(source_label, str):
        problems.append("source_label: expected a string")
        source_label = None

    if problems:
        raise BrandError("%s:\n  - " % path + "\n  - ".join(problems))

    return {
        "name": raw.get("name") or path.stem,
        "colours": colours,
        "voice": voice,
        "source_label": source_label,
    }


def apply_to_preset(preset: Dict[str, Any], brand: Dict[str, Any]) -> Dict[str, Any]:
    """A copy of ``preset`` with the brand's colours layered on top."""
    merged = dict(preset)
    merged_colours = dict(preset.get("colours", {}))
    merged_colours.update(brand.get("colours") or {})
    merged["colours"] = merged_colours
    return merged
