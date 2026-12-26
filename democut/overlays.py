"""What a scene may stick on top of its proof, and where it is allowed to land.

A plan asks for overlays in one line each::

    {"sticker": "AVANT"}
    {"emoji": "fire"}
    {"web_image": {"query": "film editing", "mode": "insert", "text": "COUPEZ !"}}
    {"logo": {"name": "tiktok", "label": "TikTok"}}
    {"counter": {"value": 7, "label": "fichiers", "source": "ls out/"}}

This module parses them and places them. Placement is a search, not a
constant: a sticker goes to the free slot that hides the least of the thing the
scene is there to prove, and the overlap it could not avoid is reported so QA
can judge it.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from democut import theme

KINDS = ("sticker", "emoji", "web_image", "logo", "counter")
IMAGE_MODES = ("insert", "photo", "background", "cutout")
PROVIDERS = ("auto", "openverse", "commons", "pexels", "unsplash")

# Slots an author may name. The order is the preference when all are free.
SLOTS = ("top-right", "bottom-left", "bottom-right", "top-left", "right",
         "left", "bottom", "top", "center")
# On top of the scene's first private area, wherever the camera has it.
MASK_SLOT = "mask"

# Which side of a landscape photo survives the vertical crop.
IMAGE_ALIGN = ("left", "center", "right")

MAX_STICKER_CHARS = 20
MAX_EMOJI_PER_SCENE = 2
MAX_STICKERS_PER_SCENE = 4

# How long each kind stays up when the plan does not say. Stickers leave again:
# the pop out is a second visual event, and it gives the proof back.
DEFAULT_HOLD = {"sticker": 1.7, "emoji": 1.6, "web_image": 1.7, "logo": 1.8,
                "counter": 2.2}
INSERT_HOLD = 0.85

Rect = Dict[str, float]


class Overlay(object):
    def __init__(self, kind: str, at: Optional[float], hold: Optional[float],
                 slot: Optional[str], data: Dict[str, Any]):
        self.kind = kind
        self.at = at          # seconds into the scene; None lets the builder pick
        self.hold = hold
        self.slot = slot
        self.data = data

    @property
    def mode(self) -> str:
        return self.data.get("mode", "")

    def text(self) -> str:
        """What it burns into the picture, if anything."""
        if self.kind == "counter":
            return " ".join(part for part in (
                "%s%s%s" % (self.data["prefix"], format_number(self.data["value"]),
                            self.data["suffix"]), self.data["label"]) if part)
        return self.data.get("text") or self.data.get("label") or ""

    def to_dict(self) -> Dict[str, Any]:
        data = {key: value for key, value in self.data.items() if value not in ("", None)}
        for key, value in (("at", self.at), ("for", self.hold), ("slot", self.slot)):
            if value is not None:
                data[key] = value
        return data


def format_number(value: float) -> str:
    """``12500`` -> ``12 500``: French grouping, no trailing ``.0``."""
    if float(value) == int(value):
        return "{:,}".format(int(value)).replace(",", " ")
    return ("%.1f" % value).replace(".", ",")


def _number(raw: Dict, key: str, field: str, problems: List[str],
            low: float, high: float) -> Optional[float]:
    value = raw.get(key)
    if value is None:
        return None
    if (not isinstance(value, (int, float)) or isinstance(value, bool)
            or not math.isfinite(value) or not low <= value <= high):
        problems.append("%s.%s: expected %g to %g, got %r" % (field, key, low, high, value))
        return None
    return float(value)


def _string(raw: Dict, key: str, field: str, problems: List[str],
            limit: int = 80) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str) or len(value) > limit:
        problems.append("%s.%s: expected a string of at most %d characters"
                        % (field, key, limit))
        return ""
    return value.strip()


def _choice(raw: Dict, key: str, field: str, problems: List[str],
            allowed: Sequence[str], default=None):
    value = raw.get(key, default)
    if value is not None and value not in allowed:
        problems.append("%s.%s: expected one of %s, got %r"
                        % (field, key, ", ".join(allowed), value))
        return default
    return value


# The key a bare string stands for, per kind.
_SHORTHAND = {"sticker": "text", "emoji": "name", "web_image": "query",
              "logo": "name", "counter": "value"}
_FIELDS = {
    "sticker": ("text", "tone", "shape"),
    "emoji": ("name",),
    "web_image": ("query", "page", "mode", "text", "pick", "provider", "align"),
    "logo": ("name", "label"),
    "counter": ("value", "from", "prefix", "suffix", "label", "source"),
}
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def parse(raw_scene: Dict[str, Any], field: str, problems: List[str]) -> List[Overlay]:
    """Every overlay a scene asks for, in the order they should appear."""
    found = []  # type: List[Overlay]
    for kind in KINDS:
        raw = raw_scene.get(kind)
        if raw is None:
            continue
        items = raw if isinstance(raw, list) else [raw]
        for index, item in enumerate(items):
            name = "%s.%s" % (field, kind)
            if isinstance(raw, list):
                name += "[%d]" % index
            overlay = _parse_one(kind, item, name, problems)
            if overlay:
                found.append(overlay)
    for kind, limit in (("emoji", MAX_EMOJI_PER_SCENE),
                        ("sticker", MAX_STICKERS_PER_SCENE)):
        count = sum(1 for overlay in found if overlay.kind == kind)
        if count > limit:
            problems.append("%s.%s: %d on one scene, the identity allows %d"
                            % (field, kind, count, limit))
    return found


def _parse_one(kind: str, raw: Any, field: str,
               problems: List[str]) -> Optional[Overlay]:
    if not isinstance(raw, dict):
        raw = {_SHORTHAND[kind]: raw}
    known = set(_FIELDS[kind]) | {"at", "for", "slot"}
    unknown = sorted(set(raw) - known)
    if unknown:
        problems.append("%s: unknown field %s (expected %s)"
                        % (field, ", ".join(unknown), ", ".join(sorted(known))))
    before = len(problems)
    at = _number(raw, "at", field, problems, 0.0, 60.0)
    hold = _number(raw, "for", field, problems, 0.4, 30.0)
    slot = _choice(raw, "slot", field, problems, SLOTS + (MASK_SLOT,))
    data = {}  # type: Dict[str, Any]

    if kind == "sticker":
        data["text"] = _string(raw, "text", field, problems, MAX_STICKER_CHARS)
        if not data["text"]:
            problems.append("%s: a sticker needs a text" % field)
        house = theme.stamp_style(data["text"])
        data["tone"] = _choice(raw, "tone", field, problems, theme.STICKER_TONES,
                               house["tone"])
        data["shape"] = _choice(raw, "shape", field, problems, theme.STICKER_SHAPES,
                                house["shape"])
    elif kind == "emoji":
        from democut import web_assets
        data["name"] = _string(raw, "name", field, problems, 40)
        if web_assets.emoji_key(data["name"]) is None:
            problems.append("%s: no emoji called %r; one of %s"
                            % (field, data["name"], ", ".join(sorted(web_assets.EMOJI))))
    elif kind == "web_image":
        data["query"] = _string(raw, "query", field, problems, 100)
        data["page"] = _string(raw, "page", field, problems, 300)
        if data["page"] and not re.match(r"https://[^\s/]+\.[^\s]+$", data["page"]):
            problems.append("%s.page: expected the https address of a product page" % field)
        if len(data["query"]) < 2 and not data["page"]:
            problems.append("%s: an image needs a search query" % field)
        data["mode"] = _choice(raw, "mode", field, problems, IMAGE_MODES, "insert")
        if data["mode"] == "cutout" and not data["page"]:
            problems.append("%s: cutout is for a product's own icon, from its page" % field)
        data["align"] = _choice(raw, "align", field, problems, IMAGE_ALIGN, "center")
        data["text"] = _string(raw, "text", field, problems, 28)
        data["provider"] = _choice(raw, "provider", field, problems, PROVIDERS, "auto")
        pick = raw.get("pick")
        if pick is not None and (isinstance(pick, bool) or not (
                isinstance(pick, int) and 0 <= pick < 50
                or isinstance(pick, str) and 0 < len(pick) < 200)):
            problems.append("%s.pick: expected a result number or an image id" % field)
            pick = None
        data["pick"] = pick
    elif kind == "logo":
        data["name"] = _string(raw, "name", field, problems, 40).lower()
        data["label"] = _string(raw, "label", field, problems, 24)
        if not _SLUG.match(data["name"]):
            problems.append("%s: expected a Simple Icons slug such as 'github'" % field)
    elif kind == "counter":
        value = _number(raw, "value", field, problems, 0, 10 ** 9)
        if value is None:
            problems.append("%s: a counter needs a value" % field)
        data["value"] = value or 0
        data["from"] = _number(raw, "from", field, problems, 0, 10 ** 9) or 0
        for key, limit in (("prefix", 4), ("suffix", 6), ("label", 28), ("source", 200)):
            data[key] = _string(raw, key, field, problems, limit)
        if not data["source"]:
            # Editorial rule: a number on screen is a claim.
            problems.append("%s.source: required -- a big number is a claim, name "
                            "the file or timecode that backs it" % field)
    if len(problems) > before:
        return None
    return Overlay(kind, at, hold, slot, data)


# --------------------------------------------------------------------------
# Placement
# --------------------------------------------------------------------------

def overlap(one: Rect, other: Rect) -> float:
    """Shared area of two rectangles, in pixels."""
    width = min(one["x"] + one["w"], other["x"] + other["w"]) - max(one["x"], other["x"])
    height = min(one["y"] + one["h"], other["y"] + other["h"]) - max(one["y"], other["y"])
    return max(0.0, width) * max(0.0, height)


def slot_rect(slot: str, size: Tuple[float, float], area: Rect) -> Rect:
    """Where a slot puts a box of ``size`` inside ``area``."""
    width, height = size
    x = {"left": area["x"], "right": area["x"] + area["w"] - width}
    y = {"top": area["y"], "bottom": area["y"] + area["h"] - height}
    parts = slot.split("-")
    return {
        "x": next((x[part] for part in parts if part in x),
                  area["x"] + (area["w"] - width) / 2.0),
        "y": next((y[part] for part in parts if part in y),
                  area["y"] + (area["h"] - height) / 2.0),
        "w": width, "h": height,
    }


def stuck_on(target: Rect, size: Tuple[float, float], area: Rect) -> Rect:
    """A box of ``size`` centred on ``target``, kept inside ``area``."""
    x = target["x"] + (target["w"] - size[0]) / 2.0
    y = target["y"] + (target["h"] - size[1]) / 2.0
    return {"x": max(area["x"], min(area["x"] + area["w"] - size[0], x)),
            "y": max(area["y"], min(area["y"] + area["h"] - size[1], y)),
            "w": size[0], "h": size[1]}


def place(size: Tuple[float, float], area: Rect,
          obstacles: Sequence[Tuple[Rect, float]],
          slot: Optional[str] = None,
          grid: Tuple[int, int] = (5, 9)) -> Tuple[Rect, float]:
    """The slot that hides the least, and the weighted cost it still has.

    ``obstacles`` are ``(rect, weight)``: the focus is worth avoiding, a mask
    or another sticker much more so. A slot named by the plan is obeyed, except
    that it slides out of the way of anything weighing 10 or more.
    """
    def cost(rect: Rect) -> float:
        return sum(weight * overlap(rect, box) for box, weight in obstacles)

    if slot:
        rect = slot_rect(slot, size, area)
        hard = [box for box, weight in obstacles if weight >= 10]
        if not any(overlap(rect, box) for box in hard):
            return rect, cost(rect)
        tries = []
        for step in range(-24, 25):
            moved = dict(rect, y=rect["y"] + step * 40.0)
            if area["y"] <= moved["y"] <= area["y"] + area["h"] - size[1]:
                tries.append((sum(overlap(moved, box) for box in hard), abs(step), moved))
        if tries:
            chosen = min(tries, key=lambda item: item[:2])[2]
            return chosen, cost(chosen)
        return rect, cost(rect)

    candidates = []
    columns, rows = grid
    named = {}
    for index, name in enumerate(SLOTS):
        rect = slot_rect(name, size, area)
        named[(round(rect["x"]), round(rect["y"]))] = index
    for column in range(columns):
        for row in range(rows):
            rect = {
                "x": area["x"] + (area["w"] - size[0]) * column / (columns - 1.0),
                "y": area["y"] + (area["h"] - size[1]) * row / (rows - 1.0),
                "w": size[0], "h": size[1],
            }
            order = named.get((round(rect["x"]), round(rect["y"])), len(SLOTS) + row)
            candidates.append((round(cost(rect), 1), order, column, row, rect))
    best = min(candidates, key=lambda item: item[:4])
    return best[4], best[0]
