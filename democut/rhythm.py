"""The beat of a video: every visual event, and the silences between them.

The identity asks for something visual every 0.7 to 1.5 seconds. The builder
records each event it places -- a cut, a punch-in, a sticker, a terminal row, a
caption pop -- and fills the holes that are left; QA reads the same list back
from the render report, measures the longest hole itself, and fails the video
above :data:`MAX_GAP`.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

# Past this, the picture has gone quiet: the QA gate.
MAX_GAP = 1.8
# What the builder aims for, well inside the gate.
TARGET_GAP = 1.1

# Everything a viewer sees happen. Caption pops are kept apart in the report,
# so a voice-over cannot hide a picture that does nothing.
KINDS = ("open", "cut", "zoom-punch", "whip-pan", "punch", "scroll", "impact",
         "sticker", "emoji", "image", "logo", "counter", "click", "row", "type",
         "pill", "caption", "end")


def fill(times: Sequence[float], end: float, earliest: float = 0.0,
         target: float = TARGET_GAP) -> List[float]:
    """The extra beats that bring every gap between 0 and ``end`` to ``target``."""
    known = sorted({0.0, float(end)} | {t for t in times if 0.0 <= t <= end})
    added = []  # type: List[float]
    for left, right in zip(known, known[1:]):
        gap = right - left
        count = int(math.ceil(gap / target - 1e-6)) - 1
        for index in range(1, count + 1):
            at = left + gap * index / (count + 1.0)
            if at < earliest:
                at = earliest if earliest < right - 0.25 else None
            if at is not None and (not added or at - added[-1] > 0.25):
                added.append(at)
    return added


def longest_gap(times: Sequence[float], total: float) -> Tuple[float, float]:
    """The longest stretch without an event, and where it starts."""
    known = sorted({0.0, float(total)} | {t for t in times if 0.0 <= t <= total})
    return max(((right - left, left) for left, right in zip(known, known[1:])),
               default=(float(total), 0.0))


def summary(events: Sequence[Dict], total: float) -> Dict:
    """What the render report says about its own rhythm."""
    def gap(kept: Optional[Sequence[Dict]]) -> Dict:
        length, at = longest_gap([event["at"] for event in kept], total)
        return {"seconds": round(length, 3), "from": round(at, 3)}

    counts = {}  # type: Dict[str, int]
    for event in events:
        counts[event["kind"]] = counts.get(event["kind"], 0) + 1
    return {
        "limit": MAX_GAP,
        "longest_gap": gap(events),
        "longest_gap_without_captions": gap(
            [event for event in events if event["kind"] != "caption"]),
        "counts": counts,
        "events": list(events),
    }
