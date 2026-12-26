"""Real advance widths, read from the bundled TrueType files.

Layout used to rest on "a glyph is about half an em wide". That is fine for a
body line and wrong for a 130 px title in a grotesque whose ``m`` is three
times its ``i``: the block either overflowed or was set too small. The three
tables needed to know better (``head``, ``hmtx``, ``cmap``) take a page to
parse, so DemoCut stays free of dependencies.

Kerning is ignored: it only ever tightens these faces, so a measured width is
a safe upper bound.
"""

from __future__ import annotations

import struct
from typing import Dict, List, Sequence, Tuple

from democut import assets


class FontMetrics(object):
    def __init__(self, path):
        with open(str(path), "rb") as handle:
            self._data = handle.read()
        self._tables = {}  # type: Dict[bytes, int]
        for index in range(self._u16(4)):
            record = 12 + 16 * index
            self._tables[self._data[record:record + 4]] = self._u32(record + 8)
        self.units = self._u16(self._tables[b"head"] + 18)
        self._long_metrics = self._u16(self._tables[b"hhea"] + 34)
        self._cmap = self._read_cmap()
        self._advances = {}  # type: Dict[str, float]
        self.ascent, self.descent = self._read_heights()

    def _u16(self, at: int) -> int:
        return struct.unpack_from(">H", self._data, at)[0]

    def _s16(self, at: int) -> int:
        return struct.unpack_from(">h", self._data, at)[0]

    def _u32(self, at: int) -> int:
        return struct.unpack_from(">I", self._data, at)[0]

    def _read_heights(self) -> Tuple[float, float]:
        """Above and below the baseline, in ems, as a browser reads them."""
        table, at = self._tables[b"hhea"], 4
        os2 = self._tables.get(b"OS/2")
        if os2 and self._u16(os2 + 62) & 0x80:      # USE_TYPO_METRICS
            table, at = os2, 68
        return self._s16(table + at) / float(self.units), -self._s16(table + at + 2) / float(self.units)

    def ink(self, text: str) -> Tuple[float, float]:
        """How far ``text`` is inked above and below its baseline, in ems."""
        tops, bottoms = [], []
        loca, glyf = self._tables[b"loca"], self._tables[b"glyf"]
        wide = self._u16(self._tables[b"head"] + 50)
        for char in text:
            glyph = self._cmap.get(ord(char), 0)
            start, end = ((self._u32(loca + 4 * index) if wide else 2 * self._u16(loca + 2 * index))
                          for index in (glyph, glyph + 1))
            if end > start:             # a space has no outline
                bottoms.append(self._s16(glyf + start + 4))
                tops.append(self._s16(glyf + start + 8))
        if not tops:
            return 0.0, 0.0
        return max(tops) / float(self.units), -min(bottoms) / float(self.units)

    def _read_cmap(self) -> Dict[int, int]:
        base = self._tables[b"cmap"]
        for index in range(self._u16(base + 2)):
            offset = base + self._u32(base + 4 + 8 * index + 4)
            if self._u16(offset) == 4:
                return self._read_format4(offset)
        raise ValueError("no format 4 cmap: not a font DemoCut bundles")

    def _read_format4(self, base: int) -> Dict[int, int]:
        count = self._u16(base + 6) // 2
        ends, starts = base + 14, base + 16 + 2 * count
        deltas, ranges = starts + 2 * count, starts + 4 * count
        mapping = {}  # type: Dict[int, int]
        for segment in range(count):
            start = self._u16(starts + 2 * segment)
            end = self._u16(ends + 2 * segment)
            delta = self._u16(deltas + 2 * segment)
            offset = self._u16(ranges + 2 * segment)
            for code in range(start, min(end, 0xFFFE) + 1):
                if offset:
                    at = ranges + 2 * segment + offset + 2 * (code - start)
                    glyph = self._u16(at)
                    glyph = (glyph + delta) & 0xFFFF if glyph else 0
                else:
                    glyph = (code + delta) & 0xFFFF
                if glyph:
                    mapping[code] = glyph
        return mapping

    def advance(self, char: str) -> float:
        """Advance of one character, in ems."""
        if char not in self._advances:
            glyph = min(self._cmap.get(ord(char), 0), self._long_metrics - 1)
            self._advances[char] = (
                self._u16(self._tables[b"hmtx"] + 4 * glyph) / float(self.units)
            )
        return self._advances[char]

    def has(self, char: str) -> bool:
        return ord(char) in self._cmap


_LOADED = {}  # type: Dict[str, FontMetrics]


def metrics(role: str) -> FontMetrics:
    if role not in _LOADED:
        _LOADED[role] = FontMetrics(assets.font_path(role))
    return _LOADED[role]


def text_width(text: str, role: str, size: float, tracking: float = 0.0) -> float:
    """Width in pixels of ``text`` set at ``size``; ``tracking`` is in ems."""
    font = metrics(role)
    return size * (sum(font.advance(char) for char in text) + tracking * len(text))


# A run is a word and its role: a title mixes two of them. A role is a font
# role unless ``faces`` sends it to another one, which is how a type pairing
# sets the marked word in the same face as the rest and still knows which it is.
Run = Tuple[str, str]


def runs_width(runs: Sequence[Run], size: float, tracking: float = 0.0,
               scale: Dict[str, float] = None, faces: Dict[str, str] = None) -> float:
    """Width of a line of words, spaces included."""
    scale, faces = scale or {}, faces or {}

    def width(text: str, role: str, at: float) -> float:
        return text_width(text, faces.get(role, role), at, tracking)
    space = width(" ", runs[0][1], size * scale.get("display", 1.0)) if runs else 0.0
    return (sum(width(word, role, size * scale.get(role, 1.0)) for word, role in runs)
            + space * max(0, len(runs) - 1))


def _break(runs: Sequence[Run], width: float, measure) -> List[List[Run]]:
    lines = [[]]  # type: List[List[Run]]
    for run in runs:
        if lines[-1] and measure(lines[-1] + [run]) > width:
            lines.append([])
        lines[-1].append(run)
    return lines


def fit_runs(runs: Sequence[Run], width: float, size: int, minimum: int,
             max_lines: int, tracking: float = 0.0, scale: Dict[str, float] = None,
             faces: Dict[str, str] = None) -> Tuple[List[List[Run]], int]:
    """The largest type that sets ``runs`` in ``max_lines`` lines of ``width``.

    Lines are balanced afterwards -- the narrowest measure that keeps the same
    number of lines -- so a title never ends on one word alone.
    """
    def at(candidate: int):
        return lambda line: runs_width(line, candidate, tracking, scale, faces)

    chosen = int(minimum)
    for candidate in range(int(size), int(minimum) - 1, -2):
        lines = _break(runs, width, at(candidate))
        if len(lines) <= max_lines and all(at(candidate)(line) <= width for line in lines):
            chosen = candidate
            break
    lines = _break(runs, width, at(chosen))
    measure = width
    while measure > width * 0.3:
        tighter = _break(runs, measure, at(chosen))
        if len(tighter) > len(lines) or any(at(chosen)(line) > measure for line in tighter):
            break
        lines = tighter
        measure -= max(8.0, width * 0.02)
    return lines, chosen
