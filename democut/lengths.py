"""How long a video is meant to last: the usual short one, or the long one.

The long one exists for the subjects that have enough to show: the problem, the
proofs one by one, what the product does not do, and the last word. It is worse
than a short one when it is padded, so it is refused under :data:`PROOFS` real
proofs, and when they do not fill a minute.
"""

from __future__ import annotations

from typing import Any, List

from democut import EXPORT

SHORT, LONG = "short", "long"
NAMES = (SHORT, LONG)
WINDOWS = {SHORT: (EXPORT["min_duration"], EXPORT["max_duration"]), LONG: (60.0, 75.0)}
# What a long draft aims for, scene by scene: each cut then takes CUT seconds back, as the two
# scenes are on screen together.
AIM = 70.0
CUT = 14 / 30.0
PROOFS = 4


def parse(raw: Any, problems: List[str]) -> str:
    if raw is None:
        return SHORT
    if raw not in NAMES:
        problems.append("length: expected one of %s, got %r" % (", ".join(NAMES), raw))
        return SHORT
    return raw
