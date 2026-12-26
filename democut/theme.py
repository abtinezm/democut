"""The identity tokens, in the one file both engines and the presets read.

``assets/identity.json`` holds the palette, the type system and the look of the
house stamps (see ``docs/IDENTITY.md``). Presets pick from the palette and
nothing else does: the Remotion side receives its colours through the props, so
there is no second copy of ``#C8FF2E`` to fall out of step.
"""

from __future__ import annotations

import json
from typing import Dict

from democut import assets

IDENTITY = json.loads(
    (assets.ASSETS_DIR / "identity.json").read_text(encoding="utf-8")
)  # type: Dict

PALETTE = IDENTITY["palette"]  # type: Dict[str, str]
TYPE = IDENTITY["type"]  # type: Dict[str, Dict[str, str]]
STAMPS = IDENTITY["stamps"]  # type: Dict[str, Dict[str, str]]

STICKER_TONES = ("paper", "volt", "tomato", "ink")
STICKER_SHAPES = ("stamp", "tape", "burst")


def stamp_style(text: str) -> Dict[str, str]:
    """Tone and shape of a stamp; a word the identity does not name is paper."""
    return dict(STAMPS.get(text.strip().upper(), {"tone": "paper", "shape": "stamp"}))


def _channel(value: int) -> float:
    ratio = value / 255.0
    return ratio / 12.92 if ratio <= 0.03928 else ((ratio + 0.055) / 1.055) ** 2.4


def luminance(colour: str) -> float:
    """Relative luminance of ``#RRGGBB``, as WCAG defines it."""
    value = colour.lstrip("#")
    red, green, blue = (_channel(int(value[at:at + 2], 16)) for at in (0, 2, 4))
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    light, dark = sorted((luminance(one), luminance(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def ink_on(colour: str) -> str:
    """Ink or paper, whichever reads better on ``colour``."""
    return max((PALETTE["ink"], PALETTE["paper"]),
               key=lambda candidate: contrast(candidate, colour))
