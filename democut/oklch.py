"""Just enough OKLCH to move a colour without changing what colour it is.

OKLCH splits a colour into lightness, chroma and hue the way an eye does, so a
brand's yellow can be darkened until it reads and still be that yellow. The
matrices are Björn Ottosson's (https://bottosson.github.io/posts/oklab/).
"""

from __future__ import annotations

import math
from typing import Tuple

LCH = Tuple[float, float, float]


def _to_linear(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _from_linear(value: float) -> float:
    return value * 12.92 if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def from_hex(colour: str) -> LCH:
    """``#RRGGBB`` as lightness 0..1, chroma 0..0.4 and hue in degrees."""
    value = colour.lstrip("#")
    red, green, blue = (_to_linear(int(value[at:at + 2], 16) / 255.0) for at in (0, 2, 4))
    long = (0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue) ** (1 / 3)
    medium = (0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue) ** (1 / 3)
    short = (0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue) ** (1 / 3)
    a = 1.9779984951 * long - 2.4285922050 * medium + 0.4505937099 * short
    b = 0.0259040371 * long + 0.7827717662 * medium - 0.8086757660 * short
    lightness = 0.2104542553 * long + 0.7936177850 * medium - 0.0040720468 * short
    return lightness, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360


def _linear_rgb(lch: LCH) -> Tuple[float, float, float]:
    lightness, chroma, hue = lch
    a, b = chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))
    long = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    medium = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    short = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return (4.0767416621 * long - 3.3077115913 * medium + 0.2309699292 * short,
            -1.2684380046 * long + 2.6097574011 * medium - 0.3413193965 * short,
            -0.0041960863 * long - 0.7034186147 * medium + 1.7076147010 * short)


def in_gamut(lch: LCH) -> bool:
    """Can a screen show it?"""
    return all(-1e-4 <= channel <= 1 + 1e-4 for channel in _linear_rgb(lch))


def fit(lch: LCH) -> LCH:
    """The same lightness and hue, with the most chroma sRGB can hold."""
    if in_gamut(lch):
        return lch
    lightness, high, hue = lch
    low = 0.0
    for _ in range(24):
        middle = (low + high) / 2
        if in_gamut((lightness, middle, hue)):
            low = middle
        else:
            high = middle
    return lightness, low, hue


def to_hex(lch: LCH) -> str:
    """The nearest ``#RRGGBB``; what sRGB cannot show loses chroma, not hue."""
    return "#" + "".join(
        "%02X" % int(round(255 * _from_linear(min(1.0, max(0.0, channel)))))
        for channel in _linear_rgb(fit(lch)))


def hue_distance(one: float, other: float) -> float:
    """Degrees between two hues, the short way round."""
    return abs((one - other + 180) % 360 - 180)
