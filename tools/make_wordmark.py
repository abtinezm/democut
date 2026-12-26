#!/usr/bin/env python3
"""Draw the DemoCut wordmark as vectors, from the bundled display face.

    python3 tools/make_wordmark.py [--icons]

Bricolage Grotesque ExtraBold's own outlines, the "C" sliced along the house
cut angle, a Volt line through the slice and a crop mark top-left. Written
twice from one set of paths: ``democut/assets/wordmark.svg`` for documents and
``motion/src/wordmark.ts`` for the renderer. The badges somebody may put in their
README, one per language, are drawn the same way. No raster, no font needed to view.
The Studio gets its own two: the word in Ink for a light project, and an icon
made of the same sliced C. ``--icons`` also takes that icon's pictures, with the
renderer's Chrome, for the systems that want PNG.
"""

from __future__ import annotations

import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import platform_support as plat  # noqa: E402
from democut import signing, style, theme  # noqa: E402
from democut.fontmetrics import metrics  # noqa: E402

WORD = "DemoCut"
SIZE = 200.0
TRACKING = -0.035
AIR = 0.055
BASELINE = 170.0
LEFT = 26.0
# The slope of the Cut transition (motion/src/lib/cut.ts).
ANGLE = math.radians(28)
# The line never touches a letter: the ground shows on both sides of it, so its
# contrast is the one with the ground, which style.cut_line guarantees.
LINE, KEYLINE = 11, 29


class Outlines(object):
    """Just enough of ``glyf`` for the letters used here, an accent included."""

    def __init__(self, role):
        self.font = metrics(role)
        self.data = self.font._data
        self.tables = self.font._tables
        self.long_loca = struct.unpack_from(">h", self.data, self.tables[b"head"] + 50)[0]

    def contours(self, char):
        return self._glyph(self.font._cmap[ord(char)])

    def _parts(self, at):
        """An accented letter: whole glyphs, each moved into place."""
        found, more = [], True
        while more:
            flags, glyph = struct.unpack_from(">2H", self.data, at)
            at += 4
            dx, dy = struct.unpack_from(">2h" if flags & 1 else ">2b", self.data, at)
            at += 4 if flags & 1 else 2
            if not flags & 2 or flags & (8 | 64 | 128):
                raise ValueError("only accents that are moved are read here")
            found += [[(x + dx, y + dy, on) for x, y, on in contour]
                      for contour in self._glyph(glyph)]
            more = flags & 32
        return found

    def _glyph(self, glyph):
        loca = self.tables[b"loca"]
        if self.long_loca:
            start, end = struct.unpack_from(">2I", self.data, loca + 4 * glyph)
        else:
            start, end = (2 * item for item in struct.unpack_from(">2H", self.data, loca + 2 * glyph))
        if start == end:
            return []
        at = self.tables[b"glyf"] + start
        count = struct.unpack_from(">h", self.data, at)[0]
        if count < 0:
            return self._parts(at + 10)
        at += 10
        ends = struct.unpack_from(">%dH" % count, self.data, at)
        at += 2 * count
        at += 2 + struct.unpack_from(">H", self.data, at)[0]
        total = ends[-1] + 1
        flags = []
        while len(flags) < total:
            flag = self.data[at]
            at += 1
            flags.append(flag)
            if flag & 8:
                flags.extend([flag] * self.data[at])
                at += 1

        def axis(at, short, same):
            values, value = [], 0
            for flag in flags:
                if flag & short:
                    value += self.data[at] if flag & same else -self.data[at]
                    at += 1
                elif not flag & same:
                    value += struct.unpack_from(">h", self.data, at)[0]
                    at += 2
                values.append(value)
            return values, at

        xs, at = axis(at, 2, 16)
        ys, at = axis(at, 4, 32)
        points = [(x, y, bool(flag & 1)) for x, y, flag in zip(xs, ys, flags)]
        found, begin = [], 0
        for end in ends:
            found.append(points[begin:end + 1])
            begin = end + 1
        return found


def path_of(contours, x, scale):
    """TrueType quadratics to an SVG path, flipped onto the baseline."""
    def place(px, py):
        return x + px * scale, BASELINE - py * scale

    def fmt(point):
        return "%.1f %.1f" % point

    parts = []
    for contour in contours:
        full = []
        for one, two in zip(contour, contour[1:] + contour[:1]):
            full.append(one)
            if not one[2] and not two[2]:
                full.append(((one[0] + two[0]) / 2.0, (one[1] + two[1]) / 2.0, True))
        first = next(index for index, point in enumerate(full) if point[2])
        full = full[first:] + full[:first]
        parts.append("M" + fmt(place(*full[0][:2])))
        index = 1
        while index < len(full):
            point = full[index]
            if point[2]:
                parts.append("L" + fmt(place(*point[:2])))
                index += 1
            else:
                after = full[(index + 1) % len(full)]
                parts.append("Q%s %s" % (fmt(place(*point[:2])), fmt(place(*after[:2]))))
                index += 2
        parts.append("Z")
    return "".join(parts)


def build():
    outlines = Outlines("display")
    scale = SIZE / outlines.font.units
    x, before, cut, after = LEFT, [], "", []
    centre = 0.0
    for char in WORD:
        path = path_of(outlines.contours(char), x, scale)
        advance = SIZE * outlines.font.advance(char)
        if char == "C":
            # The two halves of the C slide apart: they need air on both sides.
            x += SIZE * AIR
            path = path_of(outlines.contours(char), x, scale)
            cut, centre = path, x + advance / 2.0
        elif cut:
            after.append(path)
        else:
            before.append(path)
        x += advance + SIZE * (AIR if char == "C" else 0.0) + SIZE * TRACKING
    width = round(x + 14)
    height = 196
    cap = SIZE * 0.35
    return {
        "width": width, "height": height,
        "rest": "".join(before + after), "c": cut,
        # The slice passes through the middle of the C at the house angle.
        "cx": round(centre, 1), "cy": round(BASELINE - cap, 1),
        "dx": round(math.cos(ANGLE), 4), "dy": round(-math.sin(ANGLE), 4),
    }


def svg(mark, ink, volt):
    reach, shift, gap = 400, 7.0, 5.0
    cx, cy, dx, dy = mark["cx"], mark["cy"], mark["dx"], mark["dy"]
    nx, ny = -dy, dx

    def half(sign):
        points = [(cx - reach * dx, cy - reach * dy), (cx + reach * dx, cy + reach * dy),
                  (cx + reach * dx + sign * reach * nx, cy + reach * dy + sign * reach * ny),
                  (cx - reach * dx + sign * reach * nx, cy - reach * dy + sign * reach * ny)]
        return " ".join("%.1f,%.1f" % point for point in points)

    def move(sign):
        return "translate(%.2f %.2f)" % (sign * (gap * nx + shift * dx), sign * (gap * ny + shift * dy))

    line = 96
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %(w)d %(h)d" role="img" '
        'aria-label="DemoCut">\n'
        '<defs><clipPath id="u"><polygon points="%(up)s"/></clipPath>'
        '<clipPath id="l"><polygon points="%(low)s"/></clipPath>'
        '<mask id="k" maskUnits="userSpaceOnUse" x="0" y="0" width="%(w)d" height="%(h)d">'
        '<path d="M0 0H%(w)dV%(h)dH0Z" fill="#fff"/>'
        '<path d="%(slice)s" stroke="#000" stroke-width="%(key)d"/></mask></defs>\n'
        '<path d="M4 40V4H40" fill="none" stroke="%(volt)s" stroke-width="9"/>\n'
        '<g mask="url(#k)">\n'
        '<path d="%(rest)s" fill="%(ink)s"/>\n'
        '<g transform="%(mu)s"><path d="%(c)s" fill="%(ink)s" clip-path="url(#u)"/></g>\n'
        '<g transform="%(ml)s"><path d="%(c)s" fill="%(ink)s" clip-path="url(#l)"/></g>\n'
        '</g>\n'
        '<path d="%(slice)s" stroke="%(volt)s" stroke-width="%(line)d"/>\n'
        '</svg>\n'
    ) % {
        "w": mark["width"], "h": mark["height"], "up": half(-1), "low": half(1),
        "volt": volt, "ink": ink, "rest": mark["rest"], "c": mark["c"],
        "mu": move(-1), "ml": move(1),
        "line": LINE, "key": KEYLINE, "slice": "M%.1f %.1fL%.1f %.1f" % (
            cx - line * dx, cy - line * dy, cx + line * dx, cy + line * dy),
    }


def icon(mark, paper, ink, volt, inset=0.0):
    """The sliced C alone on Ink, with its crop mark. ``inset`` for round masks."""
    side = 512
    # The C and its line fill a little more than half of the square.
    scale = side * (0.60 - inset) / 170.0
    crop = side * (0.11 + inset * 0.9)
    reach = side * 0.13
    whole = svg(mark, paper, volt).split("\n")
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %(s)d %(s)d">\n%(defs)s\n'
        '<rect width="%(s)d" height="%(s)d" fill="%(ink)s"/>\n'
        '<path d="M%(a).1f %(b).1fV%(a).1fH%(b).1f" fill="none" stroke="%(volt)s" '
        'stroke-width="%(w).1f"/>\n'
        '<g transform="translate(%(m).1f %(m).1f) scale(%(k).4f) translate(%(x).1f %(y).1f)">\n'
        '%(c)s\n</g>\n</svg>\n'
    ) % {"s": side, "ink": ink, "volt": volt, "defs": whole[1], "c": "\n".join([whole[3]] + whole[5:9]),
         "a": crop, "b": crop + reach, "w": side * 0.027, "m": side / 2.0, "k": scale,
         "x": -mark["cx"], "y": -mark["cy"] - 1.0}


def badge(mark, words, paper, ink, volt):
    """``words``, which end on the name, as one line of outlines on Ink."""
    said = words[:-len(WORD)].strip()
    outlines = Outlines("sans_bold")
    size, high, air = 15.0, 32.0, 12.0
    scale = size / outlines.font.units
    x, letters = air, []
    for char in said:
        letters.append(path_of(outlines.contours(char), x, scale))
        x += size * outlines.font.advance(char)
    # The wordmark stands on the words' own line.
    k = 0.094
    base = 21.5
    x += 6.0 - 4 * k
    inside = svg(mark, paper, volt).split("\n", 1)[1].rsplit("</svg>", 1)[0]
    wide = round(x + mark["width"] * k + air - 1)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
        'role="img" aria-label="%s">\n<rect width="%d" height="%d" rx="4" fill="%s"/>\n'
        '<path transform="translate(0 %.2f)" d="%s" fill="%s"/>\n'
        '<g transform="translate(%.2f %.2f) scale(%.3f)">\n%s</g>\n</svg>\n'
    ) % (wide, high, wide, high, words, wide, high, ink, base - BASELINE, "".join(letters), paper,
         x, base - BASELINE * k, k, inside)


def pictures(folder, mark, colours):
    from chrome import Chrome   # only here: the SVG need nothing

    for name, side, inset in (("icon-192.png", 192, 0.0), ("icon-512.png", 512, 0.0),
                              ("icon-maskable.png", 512, 0.10), ("apple-touch.png", 180, 0.03)):
        with Chrome(side, side) as page:
            page.run("document.documentElement.innerHTML = %s" % json.dumps(
                "<body style='margin:0'>" + icon(mark, *colours, inset=inset)
                .replace("<svg ", "<svg width='%d' height='%d' style='display:block' "
                         % (side, side), 1) + "</body>"))
            page.shot(folder / name)
        print(name)
    # On a Mac's Dock an icon brings its own rounded square and the air around it.
    with Chrome(1024, 1024) as page:
        page.run("document.documentElement.innerHTML = %s" % json.dumps(
            "<body style='margin:0;background:transparent'><div style='margin:100px;width:824px;"
            "height:824px;border-radius:186px;overflow:hidden;box-shadow:inset 0 0 0 3px #2A2A31'>"
            + icon(mark, *colours, inset=0.03).replace(
                "<svg ", "<svg width='824' height='824' style='display:block;position:relative;"
                "z-index:-1' ", 1) + "</div></body>"))
        page.shot(folder / "icon-mac.png", clear=True)
    print("icon-mac.png")


def main():
    mark = build()
    colours = (theme.PALETTE["paper"], theme.PALETTE["ink"], theme.PALETTE["volt"])
    studio = ROOT / "democut" / "studio"
    # Volt does not show on Paper: there the line takes the other colour of the pair.
    plat.write_text(studio / "wordmark-ink.svg", svg(
        mark, colours[1], style.cut_line(theme.PALETTE["tomato"], colours[0])))
    plat.write_text(studio / "icon.svg", icon(mark, *colours))
    if "--icons" in sys.argv[1:]:
        pictures(studio, mark, colours)
    for tongue, words in signing.BADGE.items():
        plat.write_text(ROOT / "democut" / "assets" / ("badge-%s.svg" % tongue),
                        badge(mark, words, *colours))
    plat.write_text(ROOT / "democut" / "assets" / "wordmark.svg",
                    svg(mark, theme.PALETTE["paper"], theme.PALETTE["volt"]))
    plat.write_text(
        ROOT / "motion" / "src" / "wordmark.ts",
        "/** Generated by tools/make_wordmark.py from the display face (OFL). Do not edit. */\n"
        "export const WORDMARK = %s as const;\n" % json.dumps(mark, indent=2))
    print("wordmark: %d x %d" % (mark["width"], mark["height"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
