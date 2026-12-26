"""The ten looks as the FFmpeg engine prints them, without Remotion.

Each look has a class here with four things to draw, all of them vector shapes
on a ``Sheet`` that libass prints: what is behind a scene (halftone, grid,
ruled paper, bricks, letterbox...), what holds the proof, the caption with its
spoken word marked, and the sticker. The first two are printed once into a PNG
and nothing of them covers the proof, so a privacy mask stays a plain, opaque
rectangle. Captions and stickers are printed over the finished film.

Colours come from the look's palette and strengths from its knobs, so a
variant needs nothing of its own.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional, Sequence, Tuple

from democut import fontmetrics
from democut.sheet import (Shape, Sheet, dots, ellipse, frame_ring, inside, mix, placed, polygon,
                           rect, round_rect, stroke, svg, text_width)

W, H = 1080, 1920
SIDE = 64
STAGE_END = 1406            # the proof stops here at the latest
CAPTION_TOP, CAPTION_HEIGHT = 1436, 172
FOOT = 1650                 # under the captions: a look's own band

TORN = ("0 6%,8% 0,22% 5%,41% 1%,63% 6%,82% 0,100% 5%,99% 40%,100% 96%,84% 100%,61% 95%,"
        "38% 100%,17% 95%,1% 99%,1% 50%")
RISO_STAR = ("M0-145L30-108 72-126 82-81 126-72 108-30 145 0 108 30 126 72 82 81 72 126 30 108 "
             "0 145-30 108-72 126-82 81-126 72-108 30-145 0-108-30-126-72-82-81-72-126-30-108Z")
SCRAP_STAR = "M0-104L28-42 96-34 46 12 58 80 0 48-58 80-46 12-96-34-28-42Z"
CREATURE = ("..b........b..|...b......b...|.bbbbbbbbbbbb.|.bkkkkkkkkkkb.|bbkakkkkkkkkbb|"
            "bkkkakkkkkkkkb|bkkkkakkkkkkkb|bkkkakkaaaakkb|bbkakkkkkkkkbb|.bkkkkkkkkkkb.|"
            ".bbbbbbbbbbbb.|...b......b...|..bb......bb..")
HITS = ("ドン", "カチッ", "バン", "ピッ")


def grown(box: Dict, *by: float) -> Dict:
    """A box larger by ``by``: one number, or left, top, right and bottom."""
    left, top, right, bottom = by if len(by) == 4 else by * 4
    return {"x": box["x"] - left, "y": box["y"] - top,
            "w": box["w"] + left + right, "h": box["h"] + top + bottom}


def shifted(box: Dict, x: float, y: float) -> Dict:
    return dict(box, x=box["x"] + x, y=box["y"] + y)


def shape_of(box: Dict, radius: float = 0.0) -> Shape:
    return round_rect(box["x"], box["y"], box["w"], box["h"], radius)


def middle(box: Dict) -> Tuple[float, float]:
    return box["x"] + box["w"] / 2.0, box["y"] + box["h"] / 2.0


def torn(box: Dict, seed: int, depth: float, step: float = 60.0) -> Shape:
    """A piece of paper pulled off a pad: the same one for the same seed."""
    chance = random.Random(seed)
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    across, down = max(3, int(w / step)), max(2, int(h / step))

    def nick() -> float:
        return chance.random() * depth
    points = [(x + w * i / across, y + nick()) for i in range(across + 1)]
    points += [(x + w - nick(), y + h * i / down) for i in range(1, down)]
    points += [(x + w * i / across, y + h - nick()) for i in range(across, -1, -1)]
    points += [(x + nick(), y + h * i / down) for i in range(down - 1, 0, -1)]
    return polygon(points)


def zigzag(box: Dict) -> Shape:
    """A length of tape, its two ends cut with a saw."""
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    tooth = min(12.0, w * 0.03)
    left = [(x + tooth * (i % 2), y + h * i / 8.0) for i in range(9)]
    right = [(x + w - tooth * (i % 2), y + h - h * i / 8.0) for i in range(9)]
    return polygon(left + right)


def stepped(box: Dict, cell: float = 12.0) -> Shape:
    """A box whose corners are two pixels of an old screen short."""
    left, top = box["x"], box["y"]
    right, low = left + box["w"], top + box["h"]
    corner = [(0, 2), (1, 2), (1, 1), (2, 1), (2, 0)]
    points = [(left + a * cell, top + b * cell) for a, b in corner]
    points += [(right - a * cell, top + b * cell) for a, b in corner[::-1]]
    points += [(right - a * cell, low - b * cell) for a, b in corner]
    points += [(left + a * cell, low - b * cell) for a, b in corner[::-1]]
    return polygon(points)


def slab(box: Dict, lean: float = 12.0) -> Shape:
    """CSS ``skewX(-lean)`` of a box."""
    away = math.tan(math.radians(lean)) * box["h"] / 2.0
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    return polygon([(x + away, y), (x + w + away, y), (x + w - away, y + h), (x - away, y + h)])


def burst(box: Dict, points: int, dip: float) -> Shape:
    (cx, cy), rx, ry = middle(box), box["w"] / 2.0, box["h"] / 2.0
    corners = []
    for index in range(points * 2):
        angle = math.pi * index / points - math.pi / 2
        reach = 1.0 if index % 2 == 0 else dip
        corners.append((cx + rx * reach * math.cos(angle), cy + ry * reach * math.sin(angle)))
    return polygon(corners)


def capitals(role: str) -> float:
    """How tall the capitals of a face are, in ems."""
    return fontmetrics.metrics(role).ink("H")[0]


class Page(object):
    """What the art of one scene is drawn around."""

    def __init__(self, role: str, ground: str, index: int, count: int, project: str,
                 card: Optional[Dict] = None, title: Optional[Dict] = None):
        self.role = role                # "title", "end" or "proof"
        self.ground = ground
        self.index, self.count, self.project = index, count, project
        self.card, self.title = card, title
        self.words = []                 # type: List[Dict]
        self.drawn = []                 # type: List[Dict]   # figures a sticker goes around

    def clear(self, box: Dict) -> bool:
        """No word of a title or a command is in ``box``: a figure can be drawn there."""
        free = not any(word["x"] < box["x"] + box["w"] and box["x"] < word["x"] + word["w"]
                       and word["y"] < box["y"] + box["h"] and box["y"] < word["y"] + word["h"]
                       for word in self.words)
        if free:
            self.drawn.append(box)
        return free


class Look(object):
    """What the looks have in common. ``page`` and ``hold`` go behind the proof."""

    grain = 0                           # of the paper, or of the film
    gap = 56                            # between a title and the command under it
    poster_tone = None                  # type: Optional[str]   # where the art changes the ground

    def __init__(self, look: Dict):
        self.look, self.c, self.k = look, look["palette"], look["knobs"]
        self.faces = look["faces"]
        self.marks = type(self).mark is not Look.mark   # or it only changes colour

    # -- behind ------------------------------------------------------------

    def page(self, sheet: Sheet, page: Page) -> None:
        raise NotImplementedError

    def hold(self, sheet: Sheet, card: Dict) -> None:
        """What is around the proof: a shadow, a mount, light."""

    # -- type --------------------------------------------------------------

    def heading(self, sheet: Sheet, box: Dict) -> None:
        """Under a headline, where the art would make it hard to read."""

    def say(self, sheet: Sheet, x: float, line: float, text: str, size: float, colour: str,
            face: str = "label", align: str = "left", **kwargs) -> float:
        role = self.faces.get(face, face)
        wide = text_width(text, role, size, kwargs.get("tracking", 0.0))
        x -= wide if align == "right" else wide / 2.0 if align == "center" else 0.0
        sheet.text(x, line, text, role, size, colour, **kwargs)
        return wide

    def letter(self, sheet: Sheet, box: Dict, lines: Sequence[Tuple[str, float]],
               colour: str) -> None:
        """The words of a sticker, each line with its size, in the middle of it."""
        role = self.faces["label"]
        x, y = middle(box)
        top = y - sum(size * 0.98 for _, size in lines) / 2.0
        for text, size in lines:
            wide = text_width(text, role, size, self.look["tracking"])
            sheet.text(x - wide / 2.0, top + size * (0.49 + capitals(role) / 2.0), text, role,
                       size, colour, tracking=self.look["tracking"])
            top += size * 0.98

    # -- the caption -------------------------------------------------------

    def plate(self, sheet: Sheet, box: Dict, index: int) -> None:
        """Under the words of a caption."""

    def mark(self, sheet: Sheet, box: Dict, colour: str) -> None:
        """Under a word that is marked: the accent of a title, the one being said."""

    def ink(self) -> str:
        return self.c["caption_ink"]

    def lit(self) -> str:
        """The word being said."""
        return self.c.get("caption_active_ink") or self.c["caption_active"]

    # -- the sticker -------------------------------------------------------

    def sticker(self, sheet: Sheet, box: Dict, shape: str) -> str:
        """The sticker without its words. Returns the colour they are written in."""
        raise NotImplementedError


class RisoZine(Look):
    def __init__(self, look):
        super(RisoZine, self).__init__(look)
        self.grain = int(round(24 * float(self.k["grain"])))
        self.off = float(self.k["misregistration"])

    def page(self, sheet, page):
        c = self.c
        with sheet.multiply():
            sheet.shape(dots((-40, -40, 1160, 300), 20, 15,
                             lambda u, v: 0.95 - 1.15 * v - 0.25 * u), c["accent"])
            if page.role == "proof":
                sheet.shape(dots((420, 1180, 900, 900), 30, 22,
                                 lambda u, v: 0.95 - 0.8 * v, True), c["accent"])
            else:
                top = max(760, page.title["y"] + page.title["h"] - 60) if page.title else 900
                sheet.shape(dots((250, top, 980, 980), 32, 22,
                                 lambda u, v: 0.25 + 0.75 * v, True), c["accent"])
            sheet.shape(dots((-40, 1600, 1160, 360), 22, 75,
                             lambda u, v: 1.1 * v - 0.12 + 0.2 * (0.5 - u)), c["accent2"])
        for x in (30, W - 30):          # the marks a printer lines two inks up with
            for name, away in (("accent", self.off * 0.4), ("ink", 0.0)):
                at_x, at_y = x + away, 215 + away
                sheet.shape(stroke(svg("M%g %gh32M%g %gv32" % (at_x - 16, at_y, at_x, at_y - 16)),
                                   3) + frame_ring(at_x - 10, at_y - 10, 20, 20, 3, 10), c[name])

    def hold(self, sheet, card):
        with sheet.multiply():
            sheet.shape(shape_of(shifted(grown(card, 5), self.off * 1.6, self.off * 1.6)),
                        self.c["accent2"])
        sheet.shape(shape_of(grown(card, 6)), self.c["ink"])

    def plate(self, sheet, box, index):
        paper = grown(box, 26, 8, 30, 8)
        sheet.shape(inside(shifted(paper, 9, 10), TORN), self.c["accent"])
        sheet.shape(inside(paper, TORN), self.c["caption_plate"])

    def mark(self, sheet, box, colour):
        sheet.shape(inside(grown(box, 4, 0, 6, 0), TORN), colour)

    def sticker(self, sheet, box, shape):
        c = self.c
        if shape == "burst":
            (x, y), scale = middle(box), box["w"] / 290.0
            sheet.shape(placed(svg(RISO_STAR), x, y, scale * 1.08), c["bg"])
            sheet.shape(placed(svg(RISO_STAR), x, y, scale), c["accent"])
            return c["caption_active_ink"]
        sheet.shape(inside(shifted(box, 10, 10), TORN), c["accent"])
        sheet.shape(inside(box, TORN), c["bg"])
        return c["ink"]


class SwissBrutal(Look):
    def page(self, sheet, page):
        c, loud = self.c, page.ground == self.c["accent"]
        ink = c["on_accent"] if loud else c["rule"]
        sheet.box(SIDE, 58, W - SIDE, 12, ink)
        self.say(sheet, SIDE, 110, "%02d" % page.index, 40, c["on_accent"] if loud else c["accent"])
        self.say(sheet, W - 40, 110, page.project, 40, ink, align="right")
        if not loud:
            sheet.box(0, FOOT + 10, W, H - FOOT - 10, c["footer"])
            sheet.box(SIDE, FOOT + 10, 150, 150, c["accent"])
        else:
            sheet.box(SIDE, FOOT + 10, W - SIDE, 8, ink)
        if page.role != "proof":
            tone = c["on_accent"] if loud else c["accent"]
            size = 560 * float(self.k["numeral"])
            while size > 260 and not page.clear({"x": W - 60 - 0.66 * size * len(str(page.index)),
                                                 "y": 1370 - 0.74 * size, "w": W, "h": size}):
                size -= 20
            self.say(sheet, W - 30, 1400, "%d" % page.index, size, tone, align="right",
                     tracking=-0.05)
            sheet.box(SIDE, 1400, W - SIDE, 8, ink)
        else:
            self.say(sheet, W - 40, 1868, "%d" % page.index, 240, c["on_accent"], align="right",
                     tracking=-0.05)

    def hold(self, sheet, card):
        sheet.shape(shape_of(grown(card, 6)), self.c["rule"])

    def plate(self, sheet, box, index):
        sheet.shape(shape_of(grown(box, 18, 0, 22, 0)), self.c["caption_plate"])

    def lit(self):
        return self.c["caption_active"]

    def sticker(self, sheet, box, shape):
        plain = shape == "tape"
        sheet.shape(shape_of(box), self.c["ink" if plain else "accent"])
        return self.c["bg" if plain else "on_accent"]


class NeonArcade(Look):
    CELL = 12

    def page(self, sheet, page):
        c, cell = self.c, self.CELL
        glow = float(self.k["glow"])
        sheet.shape(ellipse(540, 760, 460, 560), c["accent"], alpha=0.34 * glow, blur=170)
        sheet.box(0, 1770, W, H - 1770, mix(c["bg"], c["accent"], 46))
        for row, y in enumerate(range(1770, H, 60)):
            sheet.box(0, y, W, 6, c["bg"])
            for x in range(-72 * (row % 2), W, 144):
                sheet.box(x, y, 6, 60, c["bg"])
        sheet.box(0, 1758, W, cell, c["accent2"])
        sheet.shape([contour for x in range(36, W, 72)
                     for contour in rect(x, 1698, 24, 24)], c["accent3"])
        self.say(sheet, SIDE, 96, "1UP %06d" % (page.index * 1200), 46, c["accent3"])
        self.say(sheet, W - SIDE, 96, "NIVEAU %d" % page.index, 46, c["accent2"], align="right")
        if page.role != "proof":
            top = max(1130, page.title["y"] + page.title["h"] + 230 if page.title else 0)
            if top + 13 * 17 <= STAGE_END + 10:
                self._creature(sheet, 760, top, 17)
        lines = [contour for y in range(0, H, cell) for contour in rect(0, y, W, cell / 2)]
        sheet.shape(lines, mix(c["bg"], c["shade"], 60), alpha=float(self.k["scanlines"]))

    def _creature(self, sheet, x, y, cell):
        paint = {"b": self.c["accent2"], "k": self.c["surface"], "a": self.c["accent3"]}
        for mark, colour in paint.items():
            sheet.shape([contour for row, line in enumerate(CREATURE.split("|"))
                         for column, found in enumerate(line) if found == mark
                         for contour in rect(x + column * cell, y + row * cell, cell + 0.5,
                                             cell + 0.5)], colour)

    def hold(self, sheet, card):
        frame = grown(card, self.CELL)
        sheet.shape(shape_of(frame), self.c["accent2"], alpha=0.8 * float(self.k["glow"]), blur=36)
        sheet.shape(stepped(frame), self.c["accent2"])

    def plate(self, sheet, box, index):
        frame = grown(box, 24, 4, 24, 4)
        sheet.shape(stepped(grown(frame, 6), 8), self.c["accent2"])
        sheet.shape(stepped(frame, 8), self.c["caption_plate"])

    def mark(self, sheet, box, colour):
        sheet.shape(stepped(grown(box, 4, -10, 4, -10), 6), colour)

    def sticker(self, sheet, box, shape):
        c = self.c
        sheet.shape(stepped(shifted(box, 12, 12)), c["accent"])
        sheet.shape(stepped(box), c["accent2" if shape == "tape" else "accent3"])
        return c["bg"]


class ClayPop(Look):
    def _ball(self, sheet, x, y, r, colour):
        """A lump of clay: its shadow, itself, its shaded side and its shine."""
        c = self.c
        sheet.shape(ellipse(x + r * 0.08, y + r * 0.22, r), c["ink"], alpha=0.22, blur=r * 0.3)
        sheet.shape(ellipse(x, y, r), mix(colour, c["ink"], 14))
        sheet.shape(ellipse(x - r * 0.05, y - r * 0.07, r * 0.88), colour, blur=r * 0.12)
        sheet.shape(ellipse(x - r * 0.34, y - r * 0.4, r * 0.2, r * 0.13), c["shine"], alpha=0.75,
                    blur=5)

    def page(self, sheet, page):
        c, end = self.c, page.role == "end"
        hill = c["bg"] if end else c["accent2"]
        left = -200 if page.index % 2 else -420
        sheet.shape(ellipse(left + 850, 2100 - 16, 850, 600), c["ink"], alpha=0.16, blur=30)
        sheet.shape(ellipse(left + 850, 2100, 850, 600), hill)
        sheet.shape(ellipse(left + 760, 1590, 380, 26), c["shine"], alpha=0.35, blur=18)
        self._ball(sheet, 175 if page.index % 2 == 0 else 905, 1722, 84, c["accent"])
        self._ball(sheet, 306 if page.index % 2 == 0 else 774, 1760, 46, c["surface"])
        if page.role != "proof":
            self._ball(sheet, 905, 250, 96, c["accent2"] if end else c["accent"])
            self._ball(sheet, 785, 318, 50, c["surface"])

    def hold(self, sheet, card):
        c, ring = self.c, grown(card, 22)
        sheet.shape(shape_of(shifted(ring, 0, 24), 60), c["ink"], alpha=0.30, blur=34)
        sheet.shape(shape_of(ring, 46), mix(c["accent"], c["ink"], 16))
        sheet.shape(shape_of(grown(ring, -1, 0, 2, 5), 44), c["accent"], blur=5)
        sheet.box(ring["x"] + 60, ring["y"] + 5, ring["w"] - 120, 7, c["shine"], 3.5, alpha=0.6,
                  blur=3)

    def _pill(self, sheet, box, colour, radius):
        c = self.c
        sheet.shape(shape_of(shifted(box, 0, 12), radius), c["ink"], alpha=0.28, blur=16)
        sheet.shape(shape_of(box, radius), mix(colour, c["ink"], 14))
        sheet.shape(shape_of(grown(box, 0, 0, 0, -7), radius), colour)
        sheet.box(box["x"] + radius, box["y"] + 7, max(1, box["w"] - 2 * radius), 7, c["shine"],
                  3.5, alpha=0.7, blur=2)

    def plate(self, sheet, box, index):
        self._pill(sheet, grown(box, 26, 6, 26, 6), self.c["caption_plate"], 62)

    def mark(self, sheet, box, colour):
        sheet.shape(shape_of(grown(box, 0, -14, 0, -14), 46), colour)

    def sticker(self, sheet, box, shape):
        colour = self.c["accent2" if shape == "burst" else "surface"]
        self._pill(sheet, box, colour, box["w"] / 2.0 if shape == "burst" else 46)
        return self.c["ink"]


class EditorialLuxe(Look):
    FOLD = 1180

    def __init__(self, look):
        super(EditorialLuxe, self).__init__(look)
        self.grain = int(round(60 * float(self.k["grain"])))

    def page(self, sheet, page):
        c = self.c
        if page.ground != c["panel"]:
            top = STAGE_END - 80 if page.role == "proof" else self.FOLD
            sheet.box(0, top, W, H - top, c["panel"])
        dark = page.ground == c["panel"]
        gold = c["accent_on_panel"] if dark else c["accent"]
        self.say(sheet, SIDE, 74, page.project, 38, gold, tracking=0.08)
        self.say(sheet, W - SIDE, 74, "%d / %d" % (page.index, page.count), 38, gold,
                 face="accent", align="right")
        sheet.box(SIDE, 96, W - 2 * SIDE, 3, gold)
        sheet.box(SIDE, FOOT + 20, W - 2 * SIDE, 3, c["accent_on_panel"])
        if page.role == "proof":
            return
        foot = 1400
        if page.clear({"x": 740, "y": foot - 330, "w": 340, "h": 340}):
            self.say(sheet, W - 60, foot, "%d" % page.index, 420, c["accent_on_panel"],
                     face="accent", align="right", alpha=0.9)

    def hold(self, sheet, card):
        sheet.shape(shape_of(shifted(card, 0, 26)), self.c["shade"], alpha=0.42, blur=46)
        sheet.shape(shape_of(grown(card, 3)), self.c["accent"])

    def lit(self):
        return self.c["caption_active"]

    def sticker(self, sheet, box, shape):
        c = self.c
        if shape == "tape":
            sheet.shape(shape_of(box), c["panel"])
            sheet.shape(frame_ring(box["x"] + 8, box["y"] + 8, box["w"] - 16, box["h"] - 16, 3),
                        c["accent_on_panel"])
            return c["on_panel"]
        if shape == "stamp":
            sheet.shape(shape_of(shifted(box, 0, 12), 26), c["shade"], alpha=0.35, blur=20)
            sheet.shape(shape_of(box, 26), c["seal"])
            sheet.shape(frame_ring(box["x"] + 9, box["y"] + 9, box["w"] - 18, box["h"] - 18, 3, 18),
                        c["seal_ink"])
            return c["seal_ink"]
        (x, y), r = middle(box), min(box["w"], box["h"]) / 2.0
        sheet.shape(ellipse(x, y + 12, r), c["shade"], alpha=0.35, blur=20)
        sheet.shape(ellipse(x, y, r), c["seal"])
        sheet.shape(frame_ring(x - r + 9, y - r + 9, 2 * r - 18, 2 * r - 18, 3, r), c["seal_ink"])
        around = int(r * 0.42)
        sheet.shape([contour for step in range(around) for contour in ellipse(
            x + (r - 21) * math.cos(2 * math.pi * step / around),
            y + (r - 21) * math.sin(2 * math.pi * step / around), 2.4)], c["seal_ink"])
        return c["seal_ink"]


class Blueprint(Look):
    def page(self, sheet, page):
        c, strength = self.c, min(1.0, float(self.k["grid_strength"]))
        for step, width, alpha in ((36, 2, 0.45), (180, 4, 1.0)):
            lines = [contour for x in range(60 % step, W, step)
                     for contour in rect(x - width / 2.0, 0, width, H)]
            lines += [contour for y in range(40 % step, H, step)
                      for contour in rect(0, y - width / 2.0, W, width)]
            sheet.shape(lines, c["grid"], alpha=alpha * strength)
        x, y, w, h = 60, 1672, 960, 124
        sheet.box(x, y, w, h, c["bg"])
        sheet.shape(frame_ring(x, y, w, h, 4) + rect(x + 420, y, 4, h) + rect(x + 690, y, 4, h),
                    c["line"])
        for left, name, value in ((x + 22, "PIÈCE", page.project[:22]),
                                  (x + 442, "ÉCHELLE", "1:1"),
                                  (x + 712, "FEUILLE", "%d / %d" % (page.index, page.count))):
            self.say(sheet, left, y + 44, name, 28, c["line"])
            size = min(40, 384 / (0.65 * len(value)))     # the first cell, in this mono
            self.say(sheet, left, y + 98, value, size, c["accent"])
        if page.role != "proof" and page.clear({"x": 620, "y": 1085, "w": 420, "h": 330}):
            part = svg("M0 0H330V210H0ZM42 60L96 105 42 150M130 150H210")
            sheet.shape([[tuple((640 + px, 1150 + py) for px, py in step) for step in contour]
                         for contour in stroke(part, 7)], c["line"])
            sheet.shape(stroke(svg("M640 1150L690 1105H1020L970 1150M1020 1105V1315L970 1360"), 5),
                        c["line"])
            self._size(sheet, 640, 1392, 970, "330", below=False)

    def _size(self, sheet, left, y, right, label, below=True):
        """A dimension: a line with an arrow at each end, and the number on it."""
        c = self.c
        wide = text_width(label, self.faces["label"], 32)
        mid = (left + right) / 2.0
        sheet.shape(rect(left, y - 2, mid - wide / 2 - 16 - left, 4)
                    + rect(mid + wide / 2 + 16, y - 2, right - mid - wide / 2 - 16, 4)
                    + rect(left - 2, y - 14, 4, 28) + rect(right - 2, y - 14, 4, 28)
                    + polygon([(left, y), (left + 22, y - 9), (left + 22, y + 9)])
                    + polygon([(right, y), (right - 22, y + 9), (right - 22, y - 9)]), c["line"])
        self.say(sheet, mid, y + 11, label, 32, c["accent"], align="center")

    def hold(self, sheet, card):
        frame = grown(card, 6)
        sheet.shape(shape_of(frame), self.c["line"])
        self._size(sheet, card["x"], card["y"] - 34, card["x"] + card["w"], "%d" % card["w"])

    def plate(self, sheet, box, index):
        frame = grown(box, 24, 4, 24, 4)
        sheet.shape(shape_of(frame), self.c["caption_plate"])
        sheet.shape(frame_ring(frame["x"] + 8, frame["y"] + 8, frame["w"] - 16, frame["h"] - 16, 4),
                    self.c["caption_ink"])

    def mark(self, sheet, box, colour):
        sheet.shape(shape_of(grown(box, 0, -20, 0, -20)), colour)

    def sticker(self, sheet, box, shape):
        colour = self.c["line" if shape == "tape" else "accent"]
        radius = box["w"] / 2.0 if shape == "burst" else 0
        sheet.shape(shape_of(box, radius), self.c["bg"])
        sheet.shape(frame_ring(box["x"], box["y"], box["w"], box["h"], 10, radius), colour)
        return colour


class Scrapbook(Look):
    gap = 104                           # its title is on a torn sheet

    grain = 5

    def page(self, sheet, page):
        c, mess = self.c, float(self.k["mess"])
        sheet.shape([contour for y in range(128, H, 32) for contour in rect(0, y, W, 2)],
                    c["line"], alpha=0.35)
        sheet.shape([contour for y in range(128, H, 128) for contour in rect(0, y, W, 4)],
                    c["line"], alpha=0.8)
        sheet.shape([contour for x in range(48, W, 128) for contour in rect(x, 0, 2, H)],
                    c["line"], alpha=0.45)
        sheet.box(40, 0, 5, H, c["margin"])
        if page.title and page.role != "proof":
            box = grown(page.title, 60, 70, 60, 70)
            with sheet.turned(-2.0 * mess, *middle(box)):
                self._paper(sheet, box, c["scrap"], page.index, 20)
                self._tape(sheet, box["x"] + 90, box["y"] - 30, -5)
                self._tape(sheet, box["x"] + box["w"] - 300, box["y"] + box["h"] - 45, 4)
        sheet.shape([contour for x in range(170, W, 44) for contour in rect(x, 1716, 26, 5)],
                    c["ink"])
        scissors = svg("M150 1719L64 1684M150 1719L64 1752")
        sheet.shape(stroke(scissors, 8), c["ink"])
        sheet.shape(frame_ring(26, 1652, 44, 44, 8, 22) + frame_ring(26, 1742, 44, 44, 8, 22),
                    c["ink"])
        self.say(sheet, W - SIDE, 1796, "%s, p. %d" % (page.project, page.index), 50, c["accent2"],
                 face="hand", align="right")

    def _paper(self, sheet, box, colour, seed, depth):
        shape = torn(box, seed, depth)
        with sheet.moved(5, 11):
            sheet.shape(shape, self.c["shade"], alpha=0.26, blur=11)
        sheet.shape(shape, colour)

    def _tape(self, sheet, x, y, turn, wide=210):
        box = {"x": x, "y": y, "w": wide, "h": 72}
        with sheet.turned(turn * (0.6 + 0.4 * float(self.k["mess"])), *middle(box)):
            sheet.shape(zigzag(box), self.c["tape"], alpha=0.86)

    def hold(self, sheet, card):
        c, mess = self.c, float(self.k["mess"])
        with sheet.turned(1.6 * mess, *middle(card)):
            self._paper(sheet, grown(card, 20), c["scrap"], 3, 14)
        sheet.shape(shape_of(shifted(grown(card, 16), 3, 9)), c["shade"], alpha=0.3, blur=12)
        for x, turn in ((card["x"] - 26, -7), (card["x"] + card["w"] - 184, 6)):
            self._tape(sheet, x, card["y"] - 54, turn)
        sheet.shape(shape_of(grown(card, 16)), c["caption_plate"])

    def plate(self, sheet, box, index):
        self._paper(sheet, grown(box, 28, 6, 28, 6), self.c["caption_plate"], index + 11, 9)

    def mark(self, sheet, box, colour):
        with sheet.turned(-1.2, *middle(box)):
            sheet.shape(shape_of(grown(box, 4, -26, 6, -22), 10), colour)

    def sticker(self, sheet, box, shape):
        c = self.c
        if shape == "burst":
            (x, y), scale = middle(box), box["w"] / 190.0
            star = svg(SCRAP_STAR)
            sheet.shape(placed(star, x + 5, y + 12, scale * 1.3), c["shade"], alpha=0.3, blur=10)
            sheet.shape(placed(star, x, y, scale * 1.3), c["caption_plate"])
            sheet.shape(placed(star, x, y, scale * 1.17), c["accent"])
            return c["caption_plate"]
        elif shape == "tape":
            sheet.shape(zigzag(box), c["tape"], alpha=0.92)
            return c["caption_active_ink"]
        else:
            self._paper(sheet, box, c["accent"], 5, 10)
            return c["caption_plate"]


class BreakingNews(Look):
    def page(self, sheet, page):
        c, poster = self.c, page.role != "proof"
        with sheet.turned(-12, 540, 960):
            row = "%s  %d/%d  " % (page.project.upper(), page.index, page.count)
            for index, y in enumerate(range(-60, 2100, 210)):
                self.say(sheet, -420 - 130 * (index % 3), y, row * 6, 190, c["ink"],
                         face="mono_bold", alpha=0.09 if poster else 0.06)
        if poster:
            sheet.shape(slab({"x": 860, "y": -40, "w": 420, "h": 1700}), c["surface"])
            sheet.shape(slab({"x": 990, "y": -40, "w": 60, "h": 1700}), c["accent"])
            sheet.shape(slab({"x": 1070, "y": -40, "w": 22, "h": 1700}), c["strip"])
        bug = {"x": SIDE, "y": 34, "w": 184, "h": 66}
        sheet.shape(slab(bug), c["accent"])
        x, y = middle(bug)
        self.say(sheet, x, y + 19, "FLASH", 56, c["on_accent"], align="center")
        self.say(sheet, SIDE + 214, y + 17, page.project.upper(), 48, c["ink"])
        sheet.box(0, FOOT + 16, W, 96, c["strip"])
        self.say(sheet, 220, FOOT + 82, ("%s  ■  " % page.project.upper()) * 6, 54,
                 c["on_strip"])
        sheet.shape(slab({"x": -40, "y": FOOT + 16, "w": 226, "h": 96}), c["accent"])
        self.say(sheet, 88, FOOT + 84, "%d/%d" % (page.index, page.count), 60, c["on_accent"],
                 align="center")
        sheet.box(0, FOOT + 112, W, 12, c["surface"])
        sheet.box(0, FOOT + 112, W * page.index / float(max(1, page.count)), 12, c["accent"])

    def hold(self, sheet, card):
        box = {"x": card["x"] + card["w"] * 0.32, "y": card["y"] - 34, "w": card["w"] * 0.6,
               "h": card["h"] + 68}
        sheet.shape(slab(box, 8), self.c["accent"])
        sheet.shape(shape_of(grown(card, 10)), self.c["strip"])

    def plate(self, sheet, box, index):
        sheet.box(0, box["y"] - 8, W, box["h"] + 16, self.c["caption_plate"])
        sheet.box(0, box["y"] - 8, 24, box["h"] + 16, self.c["accent"])

    def mark(self, sheet, box, colour):
        sheet.shape(slab(grown(box, 2, 0, 2, 0)), colour)

    def sticker(self, sheet, box, shape):
        sheet.shape(slab(shifted(box, -14, 14)), self.c["strip"])
        sheet.shape(slab(box), self.c["accent"])
        return self.c["on_accent"]


class Manga(Look):
    poster_tone = "volt"                # its titles are on a yellow panel

    def page(self, sheet, page):
        c, pitch = self.c, float(self.k["tone_size"])
        loud = page.ground == c["accent"]
        if page.role != "proof":        # speed, towards what is said
            title = page.title or {"x": 64, "y": 700, "w": 900, "h": 300}
            x, y = middle(title)
            if not loud:
                sheet.shape(polygon([(-20, y - 470), (W + 20, y - 610), (W + 20, y + 470),
                                     (-20, y + 610)]), c["accent"])
            chance, rays = random.Random(page.index), []  # type: random.Random, Shape
            for step in range(92):
                angle = 2 * math.pi * (step + chance.random() * 0.7) / 92
                near = 1.0 + chance.random() * 0.35
                cos, sin, wide = math.cos(angle), math.sin(angle), 0.006 + 0.012 * chance.random()
                # An ellipse around the words stays clear.
                start = (x + cos * near * (title["w"] / 2 + 130),
                         y + sin * near * (title["h"] / 2 + 190))
                rays += polygon([start, (x + 1700 * math.cos(angle - wide),
                                         y + 1700 * math.sin(angle - wide)),
                                 (x + 1700 * math.cos(angle + wide),
                                  y + 1700 * math.sin(angle + wide))])
            sheet.shape(rays, c["ink"])
        else:
            sheet.shape(dots((-20, -20, W + 40, 1240), pitch, 45, lambda u, v: 0.72 - 0.8 * v),
                        c["tone"])
        panel = polygon([(-20, 1500), (W + 20, 1330), (W + 20, H + 20), (-20, H + 20)])
        sheet.shape(panel, c["paper"])
        sheet.shape(stroke(svg("M-20 1500L1100 1330"), 14), c["ink"])
        sheet.shape(dots((520, 1640, 600, 300), pitch, 45, lambda u, v: 0.9 * u * v), c["tone"],
                    alpha=0.9)
        hit = HITS[(page.index - 1) % len(HITS)]
        with sheet.turned(-8, 860, 1740):
            self.say(sheet, W - 40, 1768, hit, 130, c["accent"], face="title", align="right",
                     outline=(c["ink"], 12))
        sheet.box(56, 1704, 118, 92, c["ink"])
        sheet.box(64, 1712, 102, 76, c["paper"])
        self.say(sheet, 115, 1770, "%d" % page.index, 54, c["ink"], align="center")

    def heading(self, sheet, box):
        """Paper under a headline: nothing reads on the tone."""
        plate = grown(box, 34, 22, 34, 22)
        sheet.shape(slab(grown(plate, 8), 8), self.c["ink"])
        sheet.shape(slab(plate, 8), self.c["paper"])

    def hold(self, sheet, card):
        frame = grown(card, 12)
        sheet.shape(shape_of(shifted(frame, 16, 16)), self.c["ink"])
        sheet.shape(shape_of(grown(frame, 6)), self.c["paper"])
        sheet.shape(shape_of(frame), self.c["ink"])

    def plate(self, sheet, box, index):
        frame = grown(box, 26, 2, 26, 2)
        x, low = frame["x"] + frame["w"] * 0.62, frame["y"] + frame["h"]
        rim = round_rect(frame["x"] - 10, frame["y"] - 10, frame["w"] + 20, frame["h"] + 20, 56)
        sheet.shape(rim, self.c["ink"])
        sheet.shape(polygon([(x - 34, low), (x + 34, low), (x + 66, low + 54)]), self.c["ink"])
        sheet.shape(shape_of(frame, 46), self.c["caption_plate"])
        sheet.shape(polygon([(x - 20, low - 4), (x + 22, low - 4), (x + 48, low + 34)]),
                    self.c["caption_plate"])

    def mark(self, sheet, box, colour):
        sheet.shape(slab(grown(box, -4, -18, -4, -18), 10), colour)

    def sticker(self, sheet, box, shape):
        c = self.c
        if shape == "burst":
            for more, colour in ((1.32, c["paper"]), (1.24, c["on_accent"]), (1.14, c["accent"])):
                by = box["w"] * (more - 1) / 2.0
                sheet.shape(burst(grown(box, by), 17, 0.8), colour)
        else:
            sheet.shape(slab(grown(box, 20), 8), c["paper"])
            sheet.shape(slab(grown(box, 10), 8), c["on_accent"])
            sheet.shape(slab(box, 8), c["accent"])
        return c["on_accent"]


class CinemaNoir(Look):
    def __init__(self, look):
        super(CinemaNoir, self).__init__(look)
        self.grain = int(round(40 * float(self.k["grain"])))

    def page(self, sheet, page):
        c = self.c
        sheet.shape(ellipse(600, 760, 760, 860), c["shadow"], blur=170)
        sheet.shape(ellipse(660, 640, 430, 520), c["mid"], alpha=0.75, blur=170)
        blinds = float(self.k["blinds"])
        with sheet.skewed(-14, 540, 800):
            for y in range(230, 1330, 92):
                sheet.box(300, y, 700, 40, c["accent"], alpha=0.15 * blinds, blur=14)
        for box in ((-200, -200, 330, 2300), (950, -200, 330, 2300)):
            sheet.box(*(box + (c["bar"],)), alpha=0.75, blur=150)
        top = int(self.k["bars"]) // 2
        sheet.box(0, 0, W, min(110, top), c["bar"])
        sheet.box(0, FOOT, W, H - FOOT, c["bar"])
        self.say(sheet, SIDE, FOOT + 92, page.project, 50, c["ink"], face="serif")
        self.say(sheet, W - SIDE, FOOT + 92, "%d / %d" % (page.index, page.count), 50, c["accent"],
                 face="serif", align="right")
        wide = W - 2 * SIDE
        sheet.box(SIDE, FOOT + 124, wide, 3, c["mid"])
        sheet.box(SIDE, FOOT + 123, wide * page.index / float(max(1, page.count)), 5, c["accent"])

    def hold(self, sheet, card):
        sheet.shape(shape_of(grown(card, 20)), self.c["accent"], alpha=0.30, blur=70)
        sheet.shape(shape_of(grown(card, 12)), self.c["bar"])
        sheet.shape(shape_of(grown(card, 3)), self.c["mid"])

    def plate(self, sheet, box, index):
        sheet.shape(shape_of(grown(box, 30, -8, 30, -8), 40), self.c["caption_plate"], alpha=0.94,
                    blur=22)
        sheet.shape(shape_of(grown(box, 6, -22, 6, -22), 20), self.c["caption_plate"], alpha=0.9)

    def lit(self):
        return self.c["caption_active"]

    def sticker(self, sheet, box, shape):
        c = self.c
        sheet.shape(shape_of(grown(box, 6)), c["accent"], alpha=0.45, blur=26)
        sheet.shape(shape_of(box), c["bg"])
        sheet.shape(frame_ring(box["x"], box["y"], box["w"], box["h"], 4), c["accent"])
        return c["accent"]


LOOKS = {"riso-zine": RisoZine, "swiss-brutal": SwissBrutal, "neon-arcade": NeonArcade,
         "clay-pop": ClayPop, "editorial-luxe": EditorialLuxe, "blueprint": Blueprint,
         "scrapbook": Scrapbook, "breaking-news": BreakingNews, "manga": Manga,
         "cinema-noir": CinemaNoir}


def of(look: Optional[Dict]) -> Optional[Look]:
    """The art of a look. None for the house look, which this engine keeps plain."""
    return LOOKS[look["slug"]](look) if look else None


# --------------------------------------------------------------------------
# Over the film
# --------------------------------------------------------------------------

def caption(sheet: Sheet, art: Look, setting, pop, index: int, fps: int, align: str) -> None:
    """A pop: its plate, its words, and the one being said."""
    size, words = pop.size, [setting.spoken_case(word["text"]) for word in pop.words]
    pad, gap = round(size * setting.word_padding), round(size * setting.word_gap)
    widths = [max(text_width(word, face, size, setting.tracking)
                  for face in {setting.caption, setting.spoken}) + 2 * pad for word in words]
    whole = sum(widths) + gap * (len(words) - 1)
    height = min(CAPTION_HEIGHT - 20, round(size * 1.24))
    x = SIDE + 12 if align == "left" else (W - whole) / 2.0
    box = {"x": x, "y": CAPTION_TOP + (CAPTION_HEIGHT - height) / 2.0, "w": whole, "h": height}
    line = box["y"] + height / 2.0 + size * capitals(setting.caption) / 2.0
    start, end = int(round(pop.start * fps)), int(round(pop.end * fps))
    said = [start] + [int(round(word["start"] * fps)) for word in pop.words[1:]] + [end]
    with sheet.during(start, end):
        art.plate(sheet, box, index)

        def word_at(number: int, face: str, colour: str) -> None:
            wide = text_width(words[number], face, size, setting.tracking)
            sheet.text(lefts[number] + (widths[number] - wide) / 2.0, line, words[number], face,
                       size, colour, tracking=setting.tracking)
        lefts = [x + sum(widths[:number]) + gap * number for number in range(len(words))]
        for number in range(len(words)):
            with sheet.during(said[number], said[number + 1]):
                if art.c.get("caption_active_bg"):
                    art.mark(sheet, dict(box, x=lefts[number], w=widths[number]),
                             art.c["caption_active_bg"])
        for number in range(len(words)):
            for since, until in ((start, said[number]), (said[number + 1], end)):
                with sheet.during(since, until):
                    word_at(number, setting.caption, art.ink())
            with sheet.during(said[number], said[number + 1]):
                word_at(number, setting.spoken, art.lit())
