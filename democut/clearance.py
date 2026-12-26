"""How far apart the big things of a picture really are.

``stage.py`` lays out rectangles. What a look draws around them is larger: a
card leans and has a frame, a plate is tilted, a letter hangs under its line, a
sticker is stuck at an angle. ``engine.reach`` in the look's file says by how
much, this module turns it into the four corners that are really covered, and
the gap between two of them is what the layout, the tests and QA all go by.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

Point = Tuple[float, float]

MIN_GAP = 28           # frame pixels around a title: under 10 on a 360 px preview
ROW_GAP = 6            # what is stuck beside a line of proof does not touch it
# The house look prints its titles on plates and die-cuts its stickers.
HOUSE = {"title": {"hold": "line", "edge": [0, 0, 0, 0], "turn": [0]},
         "card": {"edge": [0, 0, 0, 0], "turn": 0},
         "sticker": {"edge": 16, "turn": 1}}


def quad(rect: Dict, edge: Sequence[float] = (0, 0, 0, 0), turn: float = 0.0,
         pivot: Optional[Point] = None) -> List[List[float]]:
    """The corners of ``rect`` grown by ``edge`` (left, top, right, bottom) and
    turned by ``turn`` degrees, clockwise as CSS does, around ``pivot``."""
    left, top = rect["x"] - edge[0], rect["y"] - edge[1]
    right, bottom = rect["x"] + rect["w"] + edge[2], rect["y"] + rect["h"] + edge[3]
    x, y = pivot or (rect["x"] + rect["w"] / 2.0, rect["y"] + rect["h"] / 2.0)
    cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    return [[round(x + (px - x) * cos - (py - y) * sin, 1),
             round(y + (px - x) * sin + (py - y) * cos, 1)]
            for px, py in ((left, top), (right, top), (right, bottom), (left, bottom))]


def bounds(corners: Sequence[Sequence[float]]) -> Dict[str, float]:
    xs, ys = [point[0] for point in corners], [point[1] for point in corners]
    return {"x": min(xs), "y": min(ys), "w": max(xs) - min(xs), "h": max(ys) - min(ys)}


def _apart(one, other) -> bool:
    """True when a side of ``one`` separates the two convex shapes."""
    for index, (ax, ay) in enumerate(one):
        bx, by = one[(index + 1) % len(one)]
        nx, ny = by - ay, ax - bx
        ours = [nx * x + ny * y for x, y in one]
        theirs = [nx * x + ny * y for x, y in other]
        if max(ours) <= min(theirs) or max(theirs) <= min(ours):
            return True
    return False


def _to_side(point, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    share = 0.0 if not length else max(0.0, min(1.0, (
        (point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length))
    return math.hypot(point[0] - a[0] - share * dx, point[1] - a[1] - share * dy)


def gap(one, other) -> float:
    """Pixels between two convex shapes, 0 when they touch or overlap."""
    if not (_apart(one, other) or _apart(other, one)):
        return 0.0
    return min(_to_side(point, side[index], side[(index + 1) % len(side)])
               for points, side in ((one, other), (other, one))
               for point in points for index in range(len(side)))


def reach_of(look: Optional[Dict]) -> Dict:
    return look["reach"] if look else HOUSE


def turned(reach: Dict, knobs: Dict, angle: float) -> float:
    """``angle``, times the knob that sets how crooked this look is."""
    return angle * float(knobs[reach["knob"]]) if reach.get("knob") else angle


def card(rect: Dict, reach: Dict, knobs: Dict, poster: bool) -> List[List[List[float]]]:
    """What the proof's frame covers. Only a poster's leans, on its bottom edge."""
    drawn = reach["card"]
    turn = turned(reach, knobs, drawn["turn"]) if poster else 0.0
    pivot = (rect["x"] + rect["w"] / 2.0, rect["y"] + float(rect["h"]))
    shapes = [quad(rect, drawn["edge"], turn, pivot)]
    for x, y, w, h, angle in drawn.get("on_poster" if poster else "on_proof", []):
        part = {"x": rect["x"] + x, "y": rect["y"] + y, "w": w, "h": h}
        shapes.append(quad(part, turn=angle + turn))
    return shapes


def rise(width: float, reach: Dict, knobs: Dict, poster: bool) -> float:
    """How far above its own rectangle a card of ``width`` reaches."""
    rect = {"x": 0.0, "y": 0.0, "w": width, "h": 0.0}
    return -min(y for shape in card(rect, reach, knobs, poster) for _, y in shape)


def crowded(layout: Dict) -> List[Dict]:
    """Every pair closer than it may be, among what is on screen together."""
    found = []
    for scene in layout.get("scenes", []):
        titles, cards, rows, stickers = ([item for item in scene["shapes"] if item["what"] == what]
                                         for what in ("title", "card", "row", "sticker"))
        pairs = [(title, other, layout["min_gap"]) for title in titles
                 for other in cards + rows + stickers]
        pairs += [(row, sticker, layout["row_gap"]) for row in rows for sticker in stickers
                  # A sticker the plan nailed to a slot hides what the plan said it may.
                  if not sticker.get("placed")]
        for one, other, least in pairs:
            if one["from"] >= other["until"] or other["from"] >= one["until"]:
                continue
            measured = gap(one["corners"], other["corners"])
            if measured < least:
                found.append({"scene": scene["scene"], "pair": [one["what"], other["what"]],
                              "text": [one.get("text", ""), other.get("text", "")],
                              "gap": round(measured, 1), "least": least})
    return sorted(found, key=lambda item: item["gap"] - item["least"])


def narrowest(layout: Dict) -> Optional[float]:
    """The smallest gap a title keeps, over the whole video."""
    gaps = [gap(title["corners"], other["corners"])
            for scene in layout.get("scenes", []) for title in scene["shapes"]
            if title["what"] == "title" for other in scene["shapes"]
            if other["what"] != "title"
            and title["from"] < other["until"] and other["from"] < title["until"]]
    return round(min(gaps), 1) if gaps else None
