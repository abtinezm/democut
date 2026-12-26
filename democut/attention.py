"""Where to look in a recording that is not the shape of a phone.

A landscape capture drawn whole in a vertical frame is a strip nobody can read,
and so is a column taller than the frame.
When the plan names no ``focus``, this finds one: what changes between two
frames is what the person was doing (typing, moving the cursor, opening a
panel), so the picture is cut to that part of the screen and follows it.

FFmpeg does the pixel work, the differences come back as a grid of some two
thousand cells per sample, and the rest is arithmetic on it. Private areas are
left out: a mask is never worth looking at.
"""

from __future__ import annotations

import os
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

from . import ffmpeg

# The picture is read this wide, in cells of this many pixels.
WIDE, CELL = 480, 8
SAMPLES = 6                 # differences a second
BUCKET = 0.5                # seconds one decision covers
CHANGED = 14                # grey levels: more than the noise of a codec
# More of the screen than this changing at once is another page, not a gesture.
PAGE = 0.35
# Share of the source's width that is shown. A 1440 px screen seen a third at
# a time is drawn more than twice its size, which is what 13 px type needs.
SHARES = (0.30, 0.36, 0.42)
SCREEN = 0.53               # `most` of a 16:10 screen, which the shares are meant for
SHARE_COST = 0.35           # what showing wider costs, per share of the width
FAINT = 6.0                 # cells changed in half a second: under it, a caret blinking
AFTER = 0.6                 # what was just done stays worth looking at, this much
MOVE_COST = 0.9             # what a pan has to win back, in decisions
MIN_STAY = 1.6              # seconds: shorter is a camera that hesitates
LEAD = 0.35                 # the camera is there before it happens
SLIDE = 0.14                # how far up or down a view moves to cut no line, of its height
EDGE = 24                   # grey levels between neighbours: the side of a letter
TOUR = 0.45                 # a second look at a still picture shows this much of the first
TOUR_AFTER = 4.0            # seconds it has to stay on screen for that

RAW = ["-an", "-f", "rawvideo", "-pix_fmt", "gray"]


class Stop(NamedTuple):
    """From ``at`` seconds into the scene, this part of the source."""

    at: float
    x: int
    y: int
    w: int
    h: int


class _View(NamedTuple):
    column: int
    row: int
    columns: int
    rows: int


Grid = List[float]


def follow(source: str, start: float, duration: float, crop: Dict[str, int], aspect: float,
           most: float, masks: Sequence[Tuple[int, int, int, int]] = (),
           clicks: Sequence[Tuple[float, int, int]] = ()) -> List[Stop]:
    """The parts of ``crop`` to show in turn, each ``aspect`` wide for its height.

    ``most`` is the share of its width that still fills the window.
    Empty when the source cannot be read: the caller then shows it whole.
    """
    try:
        stamp = os.stat(source)
        return list(_follow(os.path.abspath(source), stamp.st_mtime_ns, stamp.st_size, round(start, 3),
                            round(duration, 3), tuple(crop[key] for key in "xywh"),
                            round(aspect, 3), round(min(1.0, most), 3), tuple(masks), tuple(clicks)))
    except (OSError, ffmpeg.FFmpegError):
        return []


@lru_cache(maxsize=64)      # the Studio redraws the same scene again and again
def _follow(source, _modified, _bytes, start, duration, crop, aspect, most, masks, clicks):
    left, top, width, height = crop
    scale = WIDE / float(width)
    high = max(CELL, int(round(height * scale)) // CELL * CELL)
    columns, rows = WIDE // CELL, high // CELL
    sizes = _sizes(columns, rows, aspect, most)
    cut = "crop=%d:%d:%d:%d,scale=%d:%d:flags=area,format=gray" % (
        width, height, left, top, WIDE, high)
    still = (ffmpeg.probe(source).duration or 0.0) < 0.2
    if still:
        stills = [ffmpeg.ffmpeg(["-i", source, "-frames:v", "1", "-vf", cut] + RAW + ["pipe:1"],
                                binary_stdout=True)[1]]
        changes = []  # type: List[bytes]
    else:
        stills, changes = _watch(source, start, duration, cut, (WIDE, high), (columns, rows))
    if not stills or len(stills[0]) < WIDE * high:
        return ()
    hidden = _hidden(masks, crop, columns, rows)
    count = max(1, int(round(duration / BUCKET)))

    def detail(at: int) -> Grid:
        return _without(_detail(stills[min(at, len(stills) - 1)], columns, rows), hidden)

    def tour(at: int, stay: int) -> List[Grid]:
        return _tour(detail(at), columns, rows, stay, sizes)

    seen, weights = _gestures(changes, columns, rows, count, hidden, tour)
    for at, x, y in clicks:
        spot = [0.0] * (columns * rows)
        column = min(columns - 1, max(0, int((x - left) * scale) // CELL))
        row = min(rows - 1, max(0, int((y - top) * scale) // CELL))
        spot[row * columns + column] = 1.0
        for bucket in (int(at / BUCKET), int(at / BUCKET) + 1):
            if bucket < count:
                seen[bucket], weights[bucket] = spot, 1.0
    if not any(seen):
        seen = tour(count // 2, count)
        weights = [1.0] * count
    views = _route(seen, weights, columns, rows, sizes)

    stops = []  # type: List[Stop]
    for first, last, view in _stays(views):
        total = [sum(cells) for cells in zip(*[seen[at] for at in range(first, last) if seen[at]])]
        frame = stills[min((first + last) // 2, len(stills) - 1)]
        x, y, w, h = _settle(frame, high, view, total, columns, aspect,
                             sizes[-1][1] * CELL)
        at = max(0.0, first * BUCKET - LEAD) if first else 0.0
        stops.append(Stop(round(at, 3), int(round(left + x / scale)), int(round(top + y / scale)),
                          min(width, int(round(w / scale))), min(height, int(round(h / scale)))))
    return tuple(_merged(stops))


def _watch(source: str, start: float, duration: float, cut: str, size: Tuple[int, int],
           grid: Tuple[int, int]) -> Tuple[List[bytes], List[bytes]]:
    """A picture every half second, and the cells that changed between samples."""
    graph = ("[0:v]fps=%d,%s,split[a][b];[a]fps=%g[stills];"
             "[b]tblend=all_mode=difference,lut=y='if(gte(val,%d),255,0)',"
             "scale=%d:%d:flags=area[changes]"
             % ((SAMPLES, cut, 1 / BUCKET, CHANGED) + grid))
    with tempfile.TemporaryDirectory(prefix="democut-look-") as folder:
        names = ("stills", "changes")
        ffmpeg.ffmpeg(["-y"] + (["-ss", "%.3f" % start] if start else [])
                      + ["-t", "%.3f" % duration, "-i", source, "-filter_complex", graph]
                      + [part for name in names
                         for part in ["-map", "[%s]" % name] + RAW + [name + ".raw"]], cwd=folder)
        found = [(Path(folder) / (name + ".raw")).read_bytes() for name in names]
    return tuple([data[at:at + wide * high] for at in range(0, len(data) - wide * high + 1,
                                                            wide * high)]
                 for data, (wide, high) in zip(found, (size, grid)))


def _hidden(masks, crop, columns: int, rows: int) -> List[int]:
    side = CELL * crop[2] / float(WIDE)
    found = []
    for x, y, w, h in masks:
        for row in range(rows):
            for column in range(columns):
                if (x - side < crop[0] + column * side < x + w
                        and y - side < crop[1] + row * side < y + h):
                    found.append(row * columns + column)
    return found


def _without(grid: Grid, hidden: Sequence[int]) -> Grid:
    for at in hidden:
        grid[at] = 0.0
    return _normal(grid)


def _normal(grid: Grid) -> Grid:
    total = sum(grid)
    return [value / total for value in grid] if total else []


def _detail(frame: bytes, columns: int, rows: int) -> Grid:
    """How much is drawn in each cell: text, more than flat colour."""
    grid = [0.0] * (columns * rows)
    for y in range(0, rows * CELL, 2):
        line = frame[y * WIDE:(y + 1) * WIDE]
        base = (y // CELL) * columns
        for x, (one, other) in enumerate(zip(line, line[1:])):
            if one - other > EDGE or other - one > EDGE:
                grid[base + x // CELL] += 1.0
    return grid


def _gestures(changes: List[bytes], columns: int, rows: int, count: int, hidden: Sequence[int],
              tour) -> Tuple[List[Grid], List[float]]:
    """What moved in each half second, as shares that add up to one, and how much it matters."""
    totals = [[0.0] * (columns * rows) for _ in range(count)]
    pages = set()
    for index, frame in enumerate(changes):
        at = min(count - 1, int((index + 1.0) / SAMPLES / BUCKET))
        active = [cell for cell, value in enumerate(frame) if value > 3]
        if len(active) > PAGE * columns * rows:
            pages.add(at)
            continue
        for cell in active:
            totals[at][cell] += 1.0
    for grid in totals:
        for cell in hidden:
            grid[cell] = 0.0
    weights = [min(1.0, sum(grid) / FAINT) for grid in totals]
    found = [_normal(grid) for grid in totals]
    for at in pages:
        weights[at] = 1.0
    for at in pages:            # a new page: what is written on it, for as long as it stays
        stay = next((index for index in range(at + 1, count) if weights[index] >= 0.5), count) - at
        for index, grid in enumerate(tour(at + 1, stay)):
            found[at + index] = grid
            weights[at + index] = max(AFTER, weights[at + index])
    last = None
    for at in range(count):
        if weights[at] >= 0.5:
            last = found[at]
        elif last:
            found[at], weights[at] = last, AFTER
    return found, weights


def _tour(detail: Grid, columns: int, rows: int, count: int, sizes) -> List[Grid]:
    """Nothing moves: the fullest part, then the next one if there is time."""
    if not detail:
        return [[] for _ in range(count)]
    first = _best(detail, columns, rows, sizes)
    rest = [0.0 if _inside(at, first[1], columns) else value for at, value in enumerate(detail)]
    second = _best(rest, columns, rows, sizes)
    if count * BUCKET < TOUR_AFTER or second[0] < TOUR * first[0]:
        return [detail] * count
    # Read as a page is: from the left, then from the top.
    parts = sorted((first[1], second[1]), key=lambda view: (view.column, view.row))
    grids = [_normal([value if _inside(at, view, columns) else 0.0
                      for at, value in enumerate(detail)]) for view in parts]
    return [grids[0] if at < count / 2.0 else grids[1] for at in range(count)]


def _inside(cell: int, view: _View, columns: int) -> bool:
    row, column = divmod(cell, columns)
    return (view.column <= column < view.column + view.columns
            and view.row <= row < view.row + view.rows)


def _sizes(columns: int, rows: int, aspect: float, most: float) -> List[Tuple[float, int, int]]:
    found = []
    # The squarer the source, the more of its width; a column keeps all of it.
    for share in SHARES if most < 1 else (1.0,):
        wide = max(1, int(columns * min(most, share * max(1.0, most / SCREEN))))
        high = int(round(wide / aspect))
        if high > rows:
            wide, high = max(1, int(rows * aspect)), rows
        if (wide, high) not in [size[1:] for size in found]:
            found.append((wide / float(columns), wide, high))
    return found


def _sums(grid: Grid, columns: int, rows: int) -> List[float]:
    """The summed-area table: any rectangle's total in four reads."""
    table = [0.0] * ((columns + 1) * (rows + 1))
    for row in range(rows):
        line = 0.0
        for column in range(columns):
            line += grid[row * columns + column]
            table[(row + 1) * (columns + 1) + column + 1] = (
                table[row * (columns + 1) + column + 1] + line)
    return table


def _covered(table: List[float], view: _View, columns: int) -> float:
    span = columns + 1
    top, bottom = view.row * span, (view.row + view.rows) * span
    left, right = view.column, view.column + view.columns
    return table[bottom + right] - table[top + right] - table[bottom + left] + table[top + left]


def _best(grid: Grid, columns: int, rows: int, sizes) -> Tuple[float, _View]:
    """The view that holds most of a grid, with that grid in its middle."""
    table = _sums(grid, columns, rows)
    total = sum(grid) or 1.0
    middle = (sum(value * (at % columns) for at, value in enumerate(grid)) / total,
              sum(value * (at // columns) for at, value in enumerate(grid)) / total)
    found = (-9.0, _View(0, 0, 1, 1))
    for share, wide, high in sizes:
        for row in range(rows - high + 1):
            for column in range(columns - wide + 1):
                view = _View(column, row, wide, high)
                off = (abs(column + wide / 2.0 - middle[0]) / columns
                       + abs(row + high / 2.0 - middle[1]) / rows)
                score = _covered(table, view, columns) - SHARE_COST * share - 0.05 * off
                if score > found[0]:
                    found = (score, view)
    return _covered(table, found[1], columns), found[1]


def _route(seen: List[Grid], weights: List[float], columns: int, rows: int,
           sizes) -> List[_View]:
    """One view per half second: as much of what happens as few pans can show."""
    views = []  # type: List[_View]
    for at, grid in enumerate(seen):
        if grid and (not at or grid is not seen[at - 1]):
            view = _best(grid, columns, rows, sizes)[1]
            if view not in views:
                views.append(view)
    if not views:
        wide, high = sizes[-1][1:]
        views = [_View((columns - wide) // 2, (rows - high) // 2, wide, high)]
    tables = [_sums(grid, columns, rows) if grid else None for grid in seen]
    scores = [[weight * (_covered(table, view, columns) - SHARE_COST * view.columns / columns)
               if table else 0.0 for view in views] for table, weight in zip(tables, weights)]
    best, back = list(scores[0]), []
    for row in scores[1:]:
        leader = max(range(len(views)), key=lambda at: best[at])
        came = [at if best[at] >= best[leader] - MOVE_COST else leader for at in range(len(views))]
        best = [row[at] + (best[at] if came[at] == at else best[leader] - MOVE_COST)
                for at in range(len(views))]
        back.append(came)
    at = max(range(len(views)), key=lambda index: best[index])
    route = [at]
    for came in reversed(back):
        at = came[at]
        route.append(at)
    return [views[at] for at in reversed(route)]


def _stays(views: List[_View]) -> List[Tuple[int, int, _View]]:
    """The route as runs, none too short to be read."""
    runs = []  # type: List[List]
    for at, view in enumerate(views):
        if runs and runs[-1][2] == view:
            runs[-1][1] = at + 1
        else:
            runs.append([at, at + 1, view])
    least = int(round(MIN_STAY / BUCKET))
    at = 0
    while len(runs) > 1 and at < len(runs):
        if runs[at][1] - runs[at][0] >= least:
            at += 1
        elif at:
            runs[at - 1][1] = runs.pop(at)[1]
        else:
            runs[1][0] = runs.pop(0)[0]
    return [tuple(run) for run in runs]


def _settle(frame: bytes, high: int, view: _View, active: Grid, columns: int,
            aspect: float, widest: int) -> Tuple[float, float, float, float]:
    """Slide a view, and widen it a little, so that its sides fall between
    things: a letter cut in two reads worse than a pan that is off by a word."""
    y, w, h = view.row * CELL, view.columns * CELL, view.rows * CELL
    # What happens in the rows of the view, added up from the left.
    across = [0.0]
    for column in range(columns):
        across.append(across[-1] + sum(active[row * columns + column] for row in range(
            view.row, view.row + view.rows)) if active else 0.0)
    total = across[-1] or 1.0
    rows = range(y, min(high, y + h), 2)
    ink = [0.0] * WIDE
    for row in rows:
        line = frame[row * WIDE:(row + 1) * WIDE]
        for at, (one, other) in enumerate(zip(line, line[1:])):
            if one - other > EDGE or other - one > EDGE:
                ink[at] += 1.0 / len(rows)
    # A side needs air around it, not a lucky pixel between two letters.
    air = [sum(ink[max(0, at - 5):at + 6]) for at in range(WIDE)]
    middle = (view.column + view.columns / 2.0) * CELL
    best = (9e9, 0, w)
    for wide in range(w, int(max(w, min(widest, w * 1.3))) + 1, 4):
        for left in range(0, WIDE - wide + 1, 2):
            right = left + wide
            lost = 1.0 - (across[right // CELL] - across[-(-left // CELL)]) / total
            cost = (1.6 * (air[left] if left > 2 else 0.0)
                    + (air[right - 1] if right < WIDE - 2 else 0.0)
                    + 3.0 * lost + (wide - w) / float(w)
                    + 0.6 * abs(left + wide / 2.0 - middle) / w)
            if cost < best[0]:
                best = (cost, left, wide)
    _, left, wide = best
    tall = min(high, wide / aspect)
    busy = [row for row in range(view.row, view.row + view.rows)
            if active and any(active[row * columns + at] for at in range(
                left // CELL, min(columns, (left + wide) // CELL)))]
    centre = (busy[0] + busy[-1] + 1) / 2.0 * CELL if busy else y + h / 2.0
    top = min(max(0.0, centre - tall * 0.45), high - tall)
    return left, _between_lines(frame, high, left, wide, top, tall), wide, tall


def _between_lines(frame: bytes, high: int, left: int, wide: int, top: float,
                   tall: float) -> float:
    """Move a view up or down a little, so that its edges cut no line of text."""
    ink = []
    for row in range(high):
        line = frame[row * WIDE + left:row * WIDE + left + wide]
        ink.append(sum(1 for one, other in zip(line, line[1:]) if abs(one - other) > EDGE)
                   / float(wide))
    # Drawn larger than it is by the time the edge is reached: look around it.
    air = [sum(ink[max(0, at - 2):at + 3]) for at in range(high + 1)]
    reach, best = int(tall * SLIDE), (9e9, top)
    for step in range(-reach, reach + 1):
        at = top + step
        if not 0 <= at <= high - tall:
            continue
        first, last = int(at), min(high, int(round(at + tall)))
        # The top is read first, and the bottom is often a list that goes on.
        cost = ((2.0 * air[first] if first > 2 else 0.0)
                + (air[last] if last < high - 2 else 0.0) + 0.6 * abs(step) / tall)
        if cost < best[0]:
            best = (cost, at)
    return best[1]


def _merged(stops: List[Stop]) -> List[Stop]:
    """Two stops that show nearly the same thing are one."""
    kept = stops[:1]
    for stop in stops[1:]:
        last = kept[-1]
        across = min(last.x + last.w, stop.x + stop.w) - max(last.x, stop.x)
        down = min(last.y + last.h, stop.y + stop.h) - max(last.y, stop.y)
        if across > 0.86 * min(last.w, stop.w) and down > 0.8 * min(last.h, stop.h):
            continue
        kept.append(stop)
    return kept
