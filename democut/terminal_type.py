"""Setting a terminal transcript as large as it will go, without rewriting it.

A command goes on one line whenever the smallest legal type allows it. When it
does not, it breaks between arguments, never inside one, and the continuation
is indented like a shell's would be.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Sequence

# A terminal is not a poster: past this the lines stop reading as a transcript.
MAX_TERMINAL_LEADING = 2.0

# How much of the window a transcript should cover before lines kept whole are
# preferred over bigger, wrapped type.
MIN_TERMINAL_FILL = 0.55

# A line broken into more pieces than this no longer reads as one line.
MAX_ROWS_PER_LINE = 3

# How much larger the type must get for a transcript to be broken up.
WRAP_GAIN = 1.15


# A continuation row is indented, so it cannot be mistaken for a new line of
# output.
CONTINUATION_INDENT = "  "
# A broken command reads the way it would be typed on two lines.
SHELL_BREAK, SHELL_INDENT = " \\", "    "


def wrap_command(text: str, columns: int, shell: bool = False) -> List[str]:
    """Break a command between arguments, never between a flag and its value.

    ``shell`` marks the break as a shell does, with a backslash and a deeper
    indent. An assistant's slash command has no such notation.
    """
    shell = shell and not re.match(r"^\$ /[\w-]+(\s|$)", text)
    mark, indent = (SHELL_BREAK, SHELL_INDENT) if shell else ("", CONTINUATION_INDENT)
    words = text.split()
    pieces = []  # type: List[str]
    for word in words:
        # ``$`` stays with the program, ``-m`` with its module.
        if pieces and (pieces[-1] == "$" or re.match(r"^--?[A-Za-z][\w-]*$",
                                                      pieces[-1].split()[-1])
                       and not word.startswith("-")):
            pieces[-1] += " " + word
        else:
            pieces.append(word)
    rows = []  # type: List[str]
    for index, piece in enumerate(pieces):
        room = columns - (len(mark) if index < len(pieces) - 1 else 0)
        if rows and len(rows[-1]) + 1 + len(piece) <= room:
            rows[-1] += " " + piece
        else:
            rows.append(indent + piece if rows else piece)
    return [row + mark for row in rows[:-1]] + rows[-1:]


def wrap_terminal(text: str, columns: int) -> List[str]:
    """Break a terminal line at spaces without rewriting it.

    Runs of spaces *inside* a row are kept exactly: real command output uses
    them to line its columns up, and a transcript stamped "verbatim" may not
    quietly collapse them. Only the run a break falls on is dropped, as it is
    in any narrow terminal. Rows are balanced: the fewest that fit, then the
    narrowest width that still gives that many, so no word ends up alone under
    a full line.
    """
    # French puts a space before ``: ; ! ?``; a row may not start with one.
    pieces = re.findall(r"(\s*)(\S+(?:\s+[:;!?]+(?!\S))*)", text)
    if not pieces:
        return [""]

    def fill(width: int) -> List[str]:
        rows = [pieces[0][0] + pieces[0][1]]
        for gap, word in pieces[1:]:
            if len(rows[-1]) + len(gap) + len(word) <= width:
                rows[-1] += gap + word
            else:
                rows.append(CONTINUATION_INDENT + word)
        return rows

    rows = fill(columns)
    for width in range(columns - 1, 7, -1):
        narrower = fill(width)
        if len(narrower) > len(rows) or max(map(len, narrower)) > width:
            break
        rows = narrower
    return rows


def _fill(fitted: Dict, usable_h: float) -> float:
    """Share of the window a fitted transcript covers."""
    return (len(fitted["rows"]) * fitted["line_height"]) / max(1.0, usable_h)


def fit_terminal_block(texts: Sequence[str], usable_w: float, usable_h: float,
                       config: Dict, force: Optional[int] = None,
                       commands: Sequence[int] = ()) -> Dict:
    """Largest monospace type that shows this transcript, unwrapped if it can.

    Lines are kept whole as long as the result covers a fair share of the
    window. A handful of long lines kept whole can only be set small, which
    reads as a tiny transcript floating in a big card; those are broken at a
    space instead (see :func:`wrap_terminal`) and set much larger.

    ``commands`` are the indices of the lines somebody would type. One of those
    stays on one line at any legal size that allows it, and otherwise breaks
    between arguments, into as few rows as the smallest legal size would.
    """
    advance = float(config["mono_advance"])
    spacing = float(config["line_spacing"])
    minimum = int(config["min_font_size"])
    maximum = int(config["max_font_size"])

    def columns(size: int) -> int:
        return max(8, int(usable_w / (size * advance)))

    for index in commands:
        if len(texts[index]) <= columns(minimum):
            maximum = min(maximum, int(usable_w / (len(texts[index]) * advance)))
            continue
        # Too long even at the floor: the type still gives way until the command
        # takes no more rows than it would there.
        fewest = len(wrap_command(texts[index], columns(minimum), shell=True))
        while maximum > minimum and len(
                wrap_command(texts[index], columns(maximum), shell=True)) > fewest:
            maximum -= 1

    def height(size: int, rows: int) -> int:
        return rows * int(round(size * (1.0 + spacing)))

    def unwrapped(size: int) -> Optional[Dict]:
        if any(len(text) > columns(size) for text in texts):
            return None
        if height(size, len(texts)) > usable_h:
            return None
        return {
            "font_size": size,
            "line_height": int(round(size * (1.0 + spacing))),
            "rows": [{"text": text, "line": index}
                     for index, text in enumerate(texts)],
            "max_chars": columns(size),
            "wrapped": False,
            "fits": True,
        }

    def wrapped(size: int) -> Optional[Dict]:
        rows = []  # type: List[Dict]
        for index, text in enumerate(texts):
            if not text.strip():
                rows.append({"text": "", "line": index})
            elif len(text) <= columns(size):
                rows.append({"text": text, "line": index})
            else:
                parts = (wrap_command(text, columns(size), shell=True)
                         if index in commands else wrap_terminal(text, columns(size)))
                if len(parts) > MAX_ROWS_PER_LINE:
                    return None
                rows.extend({"text": part, "line": index} for part in parts)
        widest = max((len(row["text"]) for row in rows), default=0)
        if widest > columns(size) or height(size, len(rows)) > usable_h:
            return None
        return {
            "font_size": size,
            "line_height": int(round(size * (1.0 + spacing))),
            "rows": rows,
            "max_chars": columns(size),
            "wrapped": True,
            "fits": True,
        }

    sizes = [int(force)] if force else list(range(maximum, minimum - 1, -2))
    best_unwrapped = next(
        (candidate for candidate in (unwrapped(size) for size in sizes) if candidate),
        None,
    )
    if best_unwrapped and _fill(best_unwrapped, usable_h) >= MIN_TERMINAL_FILL:
        return best_unwrapped

    best_wrapped = next(
        (candidate for candidate in (wrapped(size) for size in sizes) if candidate),
        None,
    )
    if best_unwrapped and best_wrapped:
        # Breaking lines has to buy type that is clearly larger, or it only
        # costs the transcript its shape.
        larger = best_wrapped["font_size"] >= WRAP_GAIN * best_unwrapped["font_size"]
        return best_wrapped if larger else best_unwrapped
    if best_wrapped:
        return best_wrapped
    if best_unwrapped:
        return best_unwrapped
    floor = int(force or minimum)
    return {"font_size": floor, "line_height": int(round(floor * (1.0 + spacing))),
            "rows": [{"text": text, "line": index} for index, text in enumerate(texts)],
            "max_chars": columns(floor), "wrapped": True, "fits": False}
