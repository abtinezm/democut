"""Vector art for the FFmpeg engine: shapes and type, drawn by libass.

FFmpeg has no canvas, only ``drawbox``. libass has one: a subtitle line can
hold a drawing, with curves, holes, blur, outlines and rotation. A ``Sheet``
collects shapes and lines of type in order, in frame coordinates, and gives
back the filters that print them over a video.

* ``multiply()`` prints what is drawn inside it through the picture, the way a
  second ink does: on a white plate, then blended.
* ``during(start, end)`` limits what is drawn inside it to some frames.
* ``moved``, ``turned``, ``scaled`` and ``skewed`` transform it, type included.

A path is a list of contours. A contour starts with a point, then has steps:
one point for a line, three for a Bezier curve. A contour wound the other way
is a hole in the ones around it.
"""

from __future__ import annotations

import math
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from democut import assets, fontmetrics, platform_support as plat
from democut import escaping as esc

Point = Tuple[float, float]
Contour = List[Tuple[Point, ...]]
Shape = List[Contour]
Matrix = Tuple[float, float, float, float, float, float]

IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)  # type: Matrix
ROUND = 0.5522847498        # a quarter of a circle, as a Bezier curve
LAST = 10 ** 6              # a frame no film reaches
HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: %d
PlayResY: %d
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: None

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, \
Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, \
Alignment, MarginL, MarginR, MarginV, Encoding
Style: s,Barlow,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


# --------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------

def polygon(points: Sequence[Point]) -> Shape:
    return [[(point,) for point in points]]


def rect(x: float, y: float, w: float, h: float) -> Shape:
    return polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])


def round_rect(x: float, y: float, w: float, h: float, radius: float) -> Shape:
    r = max(0.0, min(radius, w / 2.0, h / 2.0))
    if r < 0.5:
        return rect(x, y, w, h)
    k, right, low = r * (1 - ROUND), x + w, y + h
    return [[((x + r, y),),
             ((right - r, y),), ((right - k, y), (right, y + k), (right, y + r)),
             ((right, low - r),), ((right, low - k), (right - k, low), (right - r, low)),
             ((x + r, low),), ((x + k, low), (x, low - k), (x, low - r)),
             ((x, y + r),), ((x, y + k), (x + k, y), (x + r, y))]]


def ellipse(cx: float, cy: float, rx: float, ry: Optional[float] = None) -> Shape:
    ry = rx if ry is None else ry
    a, b = rx * ROUND, ry * ROUND
    return [[((cx - rx, cy),),
             ((cx - rx, cy - b), (cx - a, cy - ry), (cx, cy - ry)),
             ((cx + a, cy - ry), (cx + rx, cy - b), (cx + rx, cy)),
             ((cx + rx, cy + b), (cx + a, cy + ry), (cx, cy + ry)),
             ((cx - a, cy + ry), (cx - rx, cy + b), (cx - rx, cy))]]


def inside(box: Dict, points: str) -> Shape:
    """A CSS ``polygon(...)`` of percentages, in ``box``."""
    pairs = [pair.split() for pair in points.split(",")]
    return polygon([(box["x"] + box["w"] * float(x.strip("%")) / 100.0,
                     box["y"] + box["h"] * float(y.strip("%")) / 100.0) for x, y in pairs])


def reverse(shape: Shape) -> Shape:
    turned = []
    for contour in shape:
        ends = [step[-1] for step in contour]
        back = [(ends[-1],)]  # type: Contour
        for index in range(len(contour) - 1, 0, -1):
            back.append(tuple(contour[index][-2::-1]) + (ends[index - 1],))
        turned.append(back)
    return turned


def ring(outer: Shape, inner: Shape) -> Shape:
    return outer + reverse(inner)


def frame_ring(x: float, y: float, w: float, h: float, width: float, radius: float = 0.0,
               out: float = 0.0) -> Shape:
    """The inside border of a box, ``width`` thick, starting ``out`` pixels outside it."""
    x, y, w, h = x - out, y - out, w + 2 * out, h + 2 * out
    radius = radius + out if radius else 0.0
    return ring(round_rect(x, y, w, h, radius),
                round_rect(x + width, y + width, w - 2 * width, h - 2 * width,
                           max(0.0, radius - width)))


def map_points(shape: Shape, move: Callable[[float, float], Point]) -> Shape:
    return [[tuple(move(*point) for point in step) for step in contour] for contour in shape]


def placed(shape: Shape, x: float, y: float, scale: float = 1.0, turn: float = 0.0,
           scale_y: Optional[float] = None) -> Shape:
    """A shape drawn around (0, 0), put at (x, y)."""
    cos, sin = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    high = scale if scale_y is None else scale_y
    return map_points(shape, lambda px, py: (x + px * scale * cos - py * high * sin,
                                             y + px * scale * sin + py * high * cos))


def _curve(points: Tuple[Point, ...], steps: int = 14) -> List[Point]:
    (ax, ay), (bx, by), (cx, cy), (dx, dy) = points
    found = []
    for index in range(1, steps + 1):
        t = index / float(steps)
        u = 1 - t
        p, q, r, s = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        found.append((p * ax + q * bx + r * cx + s * dx, p * ay + q * by + r * cy + s * dy))
    return found


def flatten(shape: Shape) -> List[List[Point]]:
    lines = []
    for contour in shape:
        line = [contour[0][0]]
        for step in contour[1:]:
            line += _curve((line[-1],) + step) if len(step) == 3 else [step[0]]
        lines.append(line)
    return lines


_SVG = re.compile(r"([MmLlHhVvCcSsZz])|(-?(?:\d+\.\d*|\.\d+|\d+)(?:e-?\d+)?)")


def svg(d: str) -> Shape:
    """The path language of SVG, less its arcs: ``M L H V C S Z`` and lower case."""
    marks = [found.groups() for found in _SVG.finditer(d)]
    shape, at, start, last = [], (0.0, 0.0), (0.0, 0.0), None  # type: Shape, Point, Point, Optional[Point]
    index, command = 0, ""

    def take(count: int) -> List[float]:
        nonlocal index
        values = [float(marks[index + step][1]) for step in range(count)]
        index += count
        return values
    while index < len(marks):
        if marks[index][0]:
            command = marks[index][0]
            index += 1
            if command in "Zz":
                if shape and shape[-1][-1][-1] != start:
                    shape[-1].append((start,))
                at, last = start, None
                continue
        lower, kind = command.islower(), command.upper()
        ox, oy = at if lower else (0.0, 0.0)
        if kind in "HV":
            value = take(1)[0]
            at = (ox + value, at[1]) if kind == "H" else (at[0], oy + value)
        elif kind in "ML":
            x, y = take(2)
            at = (ox + x, oy + y)
        else:
            values = take(6 if kind == "C" else 4)
            points = [(ox + x, oy + y) for x, y in zip(values[::2], values[1::2])]
            if kind == "S":
                points.insert(0, (2 * at[0] - last[0], 2 * at[1] - last[1]) if last else at)
            shape[-1].append(tuple(points))
            at, last = points[-1], points[1]
            continue
        last = None
        if kind == "M":
            shape.append([(at,)])
            start, command = at, "l" if lower else "L"
        else:
            shape[-1].append((at,))
    return shape


def _length(points: Sequence[Point]) -> float:
    return sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(points, points[1:]))


def stroke(shape: Shape, width: float, drawn: float = 1.0, round_ends: bool = True) -> Shape:
    """The line of a pen ``width`` wide along a path, or only the first part of it."""
    lines = [line for line in flatten(shape) if len(line) > 1]
    left = drawn * sum(map(_length, lines))
    half, found = width / 2.0, []  # type: float, Shape
    for line in lines:
        for index, (a, b) in enumerate(zip(line, line[1:])):
            long = math.hypot(b[0] - a[0], b[1] - a[1])
            if long < 1e-6 or left <= 0:
                continue
            nx, ny = (a[1] - b[1]) / long * half, (b[0] - a[0]) / long * half
            if long > left:
                b = (a[0] + (b[0] - a[0]) * left / long, a[1] + (b[1] - a[1]) * left / long)
            left -= long
            found += polygon([(a[0] - nx, a[1] - ny), (b[0] - nx, b[1] - ny),
                              (b[0] + nx, b[1] + ny), (a[0] + nx, a[1] + ny)])
            if round_ends or index:
                found += ellipse(a[0], a[1], half)
            if round_ends:
                found += ellipse(b[0], b[1], half)
    return found


def dots(box: Tuple[float, float, float, float], pitch: float, angle: float,
         cover: Callable[[float, float], float], round_box: bool = False) -> Shape:
    """A halftone: dots on a turned grid, as large as ``cover(u, v)`` asks, 0 to 1."""
    x0, y0, w, h = box
    cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    reach = int(math.ceil(math.hypot(w, h) / 2 / pitch)) + 1
    found = []  # type: Shape
    for row in range(-reach, reach + 1):
        for column in range(-reach, reach + 1):
            x = w / 2 + (column * cos - row * sin) * pitch
            y = h / 2 + (column * sin + row * cos) * pitch
            if not (0 <= x <= w and 0 <= y <= h) or not (
                    -pitch < x0 + x < 1080 + pitch and -pitch < y0 + y < 1920 + pitch):
                continue
            if round_box and math.hypot(x / w - 0.5, y / h - 0.5) > 0.5:
                continue
            r = pitch * math.sqrt(max(0.0, min(1.0, cover(x / w, y / h))) * 0.52)
            if r > 1.2:
                found += ellipse(x0 + x, y0 + y, r)
    return found


# --------------------------------------------------------------------------
# Type
# --------------------------------------------------------------------------

_LIBASS = {}  # type: Dict[str, Tuple[float, float, str]]


def _libass(role: str) -> Tuple[float, float, str]:
    """Above the baseline and in all, in ems, as libass sizes a face; the tags that pick it."""
    if role not in _LIBASS:
        font = fontmetrics.metrics(role)
        os2 = font._tables[b"OS/2"]
        up, down = (font._u16(os2 + at) / float(font.units) for at in (74, 76))
        _LIBASS[role] = (up, up + down, ("\\b1" if font._u16(os2 + 4) >= 600 else "")
                         + ("\\i1" if font._u16(os2 + 62) & 1 else ""))
    return _LIBASS[role]


def baseline(top: float, height: float, size: float, role: str) -> float:
    """Where a browser puts the baseline of a line box."""
    font = fontmetrics.metrics(role)
    return top + height / 2.0 + size * (font.ascent - font.descent) / 2.0


def _drawable(text: str, role: str) -> List[Tuple[str, str]]:
    """The text in parts, each with a face that has its characters."""
    font, parts = fontmetrics.metrics(role), []  # type: object, List[Tuple[str, str]]
    for char in text:
        face = role if font.has(char) or char == " " else "sans_bold"
        if parts and parts[-1][1] == face:
            parts[-1] = (parts[-1][0] + char, face)
        else:
            parts.append((char, face))
    return parts


def text_width(text: str, role: str, size: float, tracking: float = 0.0) -> float:
    return sum(fontmetrics.text_width(part, face, size, tracking)
               for part, face in _drawable(text, role))


# --------------------------------------------------------------------------
# Colour
# --------------------------------------------------------------------------

def channels(colour: str) -> Tuple[int, int, int]:
    value = colour.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def mix(colour: str, other: str, share: float) -> str:
    """``share`` percent of ``other`` in ``colour``, like CSS ``color-mix``."""
    return "#%02X%02X%02X" % tuple(int(round(a + (b - a) * share / 100.0))
                                   for a, b in zip(channels(colour), channels(other)))


def through(under: str, ink: str) -> str:
    """What ``ink`` looks like printed over ``under``."""
    return "#%02X%02X%02X" % tuple(int(round(a * b / 255.0))
                                   for a, b in zip(channels(under), channels(ink)))


def _ass_colour(colour: str) -> str:
    return "&H%02X%02X%02X&" % channels(colour)[::-1]


# --------------------------------------------------------------------------
# The sheet
# --------------------------------------------------------------------------

def _number(value: float) -> str:
    text = "%.2f" % value
    return text.rstrip("0").rstrip(".") if "." in text else text


class Sheet(object):
    def __init__(self, width: int = 1080, height: int = 1920, fps: int = 30):
        self.width, self.height, self.fps = width, height, fps
        self.steps = []  # type: List[Tuple[str, list]]
        self._matrix = IDENTITY
        self._from, self._to = 0, LAST
        self._clip = ""
        self._kind = "normal"

    # -- where, when and how ----------------------------------------------

    @contextmanager
    def _with(self, **values):
        before = {name: getattr(self, name) for name in values}
        for name, value in values.items():
            setattr(self, name, value)
        try:
            yield self
        finally:
            for name, value in before.items():
                setattr(self, name, value)

    def _through(self, a, b, c, d, e, f):
        A, B, C, D, E, F = self._matrix
        return self._with(_matrix=(A * a + C * b, B * a + D * b, A * c + C * d, B * c + D * d,
                                   A * e + C * f + E, B * e + D * f + F))

    def moved(self, x: float, y: float = 0.0):
        return self._through(1, 0, 0, 1, x, y)

    def _about(self, a, b, c, d, x, y):
        return self._through(a, b, c, d, x - a * x - c * y, y - b * x - d * y)

    def turned(self, angle: float, x: float, y: float):
        """Clockwise on screen, like CSS ``rotate``."""
        cos, sin = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        return self._about(cos, sin, -sin, cos, x, y)

    def scaled(self, sx: float, sy: Optional[float] = None, x: float = 0.0, y: float = 0.0):
        return self._about(sx, 0, 0, sx if sy is None else sy, x, y)

    def skewed(self, angle: float, x: float, y: float):
        """Like CSS ``skewX`` about a point."""
        return self._about(1, 0, math.tan(math.radians(angle)), 1, x, y)

    def during(self, start: float, end: float = LAST):
        return self._with(_from=max(self._from, int(start)), _to=min(self._to, int(end)))

    def multiply(self):
        return self._with(_kind="multiply")

    def clipped(self, shape: Shape, out: bool = False):
        """Nothing outside ``shape`` is printed, or nothing inside it when ``out``."""
        return self._with(_clip="\\%s(4,%s)" % ("iclip" if out else "clip", self._drawing(shape)))

    # -- what --------------------------------------------------------------

    def _say(self, tags: str, body: str) -> None:
        if self._from >= self._to:
            return
        if not self.steps or self.steps[-1][0] != self._kind:
            self.steps.append((self._kind, []))
        self.steps[-1][1].append((self._from, self._to, "{%s%s}%s" % (tags, self._clip, body)))

    def _drawing(self, shape: Shape) -> str:
        a, b, c, d, e, f = self._matrix
        parts = []
        for contour in shape:
            for index, step in enumerate(contour):
                if not index:
                    parts.append("m")
                elif len(step) != len(contour[index - 1]) or index == 1:
                    parts.append("b" if len(step) == 3 else "l")
                for x, y in step:
                    parts.append("%d %d" % (round((a * x + c * y + e) * 8),
                                            round((b * x + d * y + f) * 8)))
        return " ".join(parts)

    def shape(self, shape: Shape, colour: str, alpha: float = 1.0, blur: float = 0.0) -> None:
        """``blur`` is the radius CSS would be given."""
        if not shape or alpha <= 0.004:
            return
        tags = "\\an7\\pos(0,0)\\bord0\\1c" + _ass_colour(colour)
        if alpha < 0.996:
            tags += "\\1a&H%02X&" % int(round(255 * (1 - alpha)))
        if blur:
            tags += "\\blur%s" % _number(min(100.0, blur / 1.7))
        self._say(tags + "\\p4", self._drawing(shape) + "{\\p0}")

    def box(self, x: float, y: float, w: float, h: float, colour: str, radius: float = 0.0,
            **kwargs) -> None:
        self.shape(round_rect(x, y, w, h, radius), colour, **kwargs)

    def text(self, x: float, line: float, text: str, role: str, size: float, colour: str,
             tracking: float = 0.0, alpha: float = 1.0, blur: float = 0.0,
             outline: Optional[Tuple[str, float]] = None, hollow: bool = False) -> float:
        """One line of type from ``x`` on the baseline ``line``. Returns its width.

        ``outline`` is a colour and how far it goes outside the letters;
        ``hollow`` leaves the letters themselves empty.
        """
        start = x
        for part, face in _drawable(text, role):
            wide = fontmetrics.text_width(part, face, size, tracking)
            if part.strip():
                self._line(x, line, part, face, size, colour, tracking, alpha, blur, outline,
                           hollow)
            x += wide
        return x - start

    def _line(self, x, line, text, role, size, colour, tracking, alpha, blur, outline, hollow):
        lead = len(text) - len(text.lstrip(" "))
        x += fontmetrics.text_width(" " * lead, role, size, tracking)
        text = text.strip(" ")
        up, tall, style = _libass(role)
        a, b, c, d, e, f = self._matrix
        sx = math.hypot(a, b) or 1e-6
        turn = math.atan2(b, a)
        sy = (a * d - b * c) / sx
        skew = (a * c + b * d) / sx / (sy or 1e-6)
        px, py = a * x + c * line + e, b * x + d * line + f
        rise = size * up * sy
        # libass shears about the top of the line: put its baseline back on ours.
        left, top = -skew * rise, -rise
        px, py = (px + left * math.cos(turn) - top * math.sin(turn),
                  py + left * math.sin(turn) + top * math.cos(turn))
        tags = "\\an7\\pos(%s,%s)\\fn%s\\fs%s\\1c%s" % (
            _number(px), _number(py), assets.font_family(role), _number(size * tall),
            _ass_colour(colour))
        tags += style
        if abs(sx - 1) > 0.001 or abs(sy - 1) > 0.001:
            tags += "\\fscx%s\\fscy%s" % (_number(100 * sx), _number(100 * sy))
        if tracking:
            tags += "\\fsp%s" % _number(tracking * size)
        if abs(skew) > 0.0005:
            tags += "\\fax%.4f" % skew
        if abs(turn) > 0.0002:
            tags += "\\frz%.3f" % -math.degrees(turn)
        if outline:
            tags += "\\bord%s\\3c%s" % (_number(outline[1] * sx), _ass_colour(outline[0]))
        if hollow:
            tags += "\\1a&HFF&"
        elif alpha < 0.996:
            tags += "\\alpha&H%02X&" % int(round(255 * (1 - alpha)))
        if blur:
            tags += "\\blur%s" % _number(min(100.0, blur / 1.7))
        self._say(tags, esc.ass_escape(text))

    def picture(self, source, x: int, y: int) -> None:
        """A picture, or the label of a stream (``[clip]``), at its own size."""
        if self._from < self._to:
            self.steps.append(("picture", [(self._from, self._to, str(source), int(x), int(y))]))

    # -- printing ----------------------------------------------------------

    def _time(self, frame: int) -> str:
        cs = int(round(max(0.0, (min(frame, LAST) - 0.5) / self.fps) * 100))
        return "%d:%02d:%02d.%02d" % (cs // 360000, cs // 6000 % 60, cs // 100 % 60, cs % 100)

    def ass(self, events: Iterable[Tuple[int, int, str]]) -> str:
        """One pass, as a subtitle file."""
        return HEADER % (self.width, self.height) + "".join(
            "Dialogue: 0,%s,%s,s,,0,0,0,,%s\n" % (self._time(start), self._time(end), body)
            for start, end, body in events)

    def graph(self, work: Path, name: str, source: str, first_input: int, seconds: float,
              fonts: str = "fonts") -> Tuple[List[str], List[str], str]:
        """Filters that print the sheet over ``source``, extra inputs, and the last label.

        Files go to ``work`` under short ASCII names, FFmpeg's working folder.
        """
        filters, inputs, now, folder = [], [], source, Path(work) / "sheets"
        folder.mkdir(parents=True, exist_ok=True)
        for index, (kind, events) in enumerate(self.steps):
            after = "[%s%d]" % (name.replace("-", ""), index)
            if kind == "picture":
                start, end, path, x, y = events[0]
                label = path
                if not path.startswith("["):
                    label = "[%d:v]" % (first_input + len(inputs) // 2)
                    inputs += ["-i", path]
                    filters.append("%sformat=rgba%s" % (label, after[:-1] + "p]"))
                    label = after[:-1] + "p]"
                when = "" if start <= 0 and end >= LAST else ":enable=" + esc.filter_option(
                    "between(t,%.4f,%.4f)" % ((start - 0.5) / self.fps,
                                              (min(end, LAST) - 0.5) / self.fps))
                filters.append("%s%soverlay=x=%d:y=%d:format=gbrp:eof_action=repeat%s%s"
                               % (now, label, x, y, when, after))
            else:
                path = "sheets/%s-%02d.ass" % (name, index)
                plat.write_text(Path(work) / path, self.ass(events))
                burn = "ass=filename=%s:fontsdir=%s" % (esc.filter_path(path),
                                                        esc.filter_path(fonts))
                if kind == "normal":
                    filters.append("%s%s%s" % (now, burn, after))
                else:
                    plate = after[:-1] + "m]"
                    filters.append("color=c=white:s=%dx%d:r=%d:d=%.3f,format=gbrp,%s%s" % (
                        self.width, self.height, self.fps, seconds + 1, burn, plate))
                    filters.append("%s%sblend=all_mode=multiply:shortest=1%s" % (now, plate, after))
            now = after
        return filters, inputs, now
