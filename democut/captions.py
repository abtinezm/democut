"""Subtitles: cue building, SRT and ASS writing, and reading SRT back for QA.

Two readings of the same measured voice blocks:

* **cues** (:func:`build_cues`) are the accessible subtitle: two lines at most,
  held for as long as the sentence is spoken. They make ``captions.srt`` and
  the FFmpeg engine's burn-in.
* **pops** (:func:`build_pops`) are what the motion engine draws: one to three
  words at a time, cut where the phrase breathes. ``docs/IDENTITY.md`` asks for
  them and supersedes the "no karaoke" line of BRIEF.md P0.3.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from democut import escaping
from democut import platform_support as plat

# Barlow at the studio caption size: about 30 characters fit on a line inside
# the safe margins. Two lines is the hard ceiling from BRIEF.md.
MAX_CHARS_PER_LINE = 26
MAX_LINES = 2
MIN_CUE_DURATION = 0.7
# A trailing chunk shorter than this is an orphan word, not a cue.
MIN_CHUNK_CHARS = 14

# Prefer breaking a long block after one of these.
_BREAK_AFTER = tuple(".!?:;,")


class Cue(object):
    def __init__(self, start: float, end: float, lines: Sequence[str], scene: str = ""):
        self.start = float(start)
        self.end = float(end)
        self.lines = list(lines)
        self.scene = scene

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def to_dict(self) -> Dict:
        return {
            "scene": self.scene,
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "lines": self.lines,
        }


def wrap(text: str, max_chars: int = MAX_CHARS_PER_LINE,
         max_lines: int = MAX_LINES) -> List[str]:
    """Greedy wrap, then balance so the two lines have similar lengths."""
    words = text.split()
    if not words:
        return [""]
    lines = [""]
    for word in words:
        candidate = (lines[-1] + " " + word).strip()
        if len(candidate) <= max_chars or not lines[-1]:
            lines[-1] = candidate
        else:
            lines.append(word)
    if len(lines) == 2:
        lines = _balance(words, max_chars)
    if len(lines) > max_lines:
        # Should not happen: split_text sizes chunks first. Keep it safe anyway.
        lines = lines[: max_lines - 1] + [" ".join(lines[max_lines - 1 :])]
    return lines


def _balance(words: List[str], max_chars: int) -> List[str]:
    """Pick the two-line split whose longest line is shortest."""
    best = None
    for cut in range(1, len(words)):
        first = " ".join(words[:cut])
        second = " ".join(words[cut:])
        if len(first) > max_chars or len(second) > max_chars:
            continue
        score = (max(len(first), len(second)), abs(len(first) - len(second)))
        if best is None or score < best[0]:
            best = (score, [first, second])
    return best[1] if best else [" ".join(words)]


def split_text(text: str, max_chars: int = MAX_CHARS_PER_LINE * MAX_LINES) -> List[str]:
    """Cut a spoken block into cue-sized chunks, preferring clause boundaries."""
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return [text]
    chunks = []  # type: List[str]
    words = text.split()
    current = []  # type: List[str]
    for word in words:
        candidate = current + [word]
        if len(" ".join(candidate)) > max_chars and current:
            # Back off to the last clause boundary if there is a sensible one.
            cut = len(current)
            for index in range(len(current) - 1, max(0, len(current) // 2) - 1, -1):
                if current[index].endswith(_BREAK_AFTER):
                    cut = index + 1
                    break
            chunks.append(" ".join(current[:cut]))
            current = current[cut:] + [word]
        else:
            current = candidate
    if current:
        chunks.append(" ".join(current))
    chunks = [chunk for chunk in chunks if chunk]
    return _rebalance_orphan(chunks, max_chars)


def _rebalance_orphan(chunks: List[str], max_chars: int) -> List[str]:
    """Stop a block ending on one word alone under the proof.

    Words are handed back from the previous chunk rather than merged into it:
    merging would overflow the two-line ceiling, which is a hard rule.
    """
    while (len(chunks) > 1 and len(chunks[-1]) < MIN_CHUNK_CHARS):
        words = chunks[-2].split()
        if len(words) < 2:
            break
        candidate = " ".join(words[-1:] + [chunks[-1]])
        remainder = " ".join(words[:-1])
        if len(candidate) > max_chars or len(remainder) < MIN_CHUNK_CHARS:
            break
        chunks = chunks[:-2] + [remainder, candidate]
    return chunks


def voice_origin(scene, lead_in: float) -> float:
    """When a scene's voice starts: where the timeline put it, or after the cut."""
    placed = getattr(scene, "voice_at", None)
    return scene.start_time + (lead_in if placed is None else placed)


def build_cues(plan, track, lead_in: float = 0.12,
               max_chars: int = MAX_CHARS_PER_LINE) -> List[Cue]:
    """Lay cues on the timeline from the measured voice blocks.

    ``max_chars`` is the widest line the renderer can draw. The two engines
    draw captions at different sizes, so each passes its own figure rather
    than both pretending the studio preset's 30 characters always fit.
    """
    cues = []  # type: List[Cue]
    for scene in plan.scenes:
        if not scene.voice:
            continue
        block = track.by_scene(scene.id) if track else None
        spoken = block["duration"] if block else scene.voice_duration
        if spoken <= 0:
            continue
        chunks = split_text(scene.voice, max_chars * MAX_LINES)
        weights = [max(1, len(chunk)) for chunk in chunks]
        total_weight = float(sum(weights))
        starts = _chunk_starts(chunks, block)
        origin = cursor = voice_origin(scene, lead_in)
        scene_end = scene.start_time + scene.duration
        for index, (chunk, weight) in enumerate(zip(chunks, weights)):
            share = spoken * (weight / total_weight)
            start = cursor
            end = min(cursor + share, scene_end)
            if starts:
                stop = starts[index + 1] if index + 1 < len(starts) else spoken
                end = min(origin + stop, scene_end)
            cues.append(Cue(start, end, wrap(chunk, max_chars), scene.id))
            cursor = end
    return _enforce_minimums(cues)


def _chunk_starts(chunks: Sequence[str], block: Optional[Dict]) -> Optional[List[float]]:
    """When each chunk begins, if the block's words were timed on the audio."""
    words = (block or {}).get("words")
    if not words:
        return None
    # A chunk is cut at spaces, a token may hold two pieces ("quoi ?").
    pieces = []  # type: List[float]
    for token, word in zip(pop_tokens(block["text"]), words):
        pieces.extend([word["start"]] * len(token.split()))
    starts, at = [], 0
    for chunk in chunks:
        if at >= len(pieces):
            return None
        starts.append(pieces[at])
        at += len(chunk.split())
    return starts


def _enforce_minimums(cues: List[Cue]) -> List[Cue]:
    """Keep cues readable and strictly ordered: no overlap, none too short."""
    for index, cue in enumerate(cues):
        if cue.duration < MIN_CUE_DURATION:
            wanted = cue.start + MIN_CUE_DURATION
            after = cues[index + 1] if index + 1 < len(cues) else None
            if after and after.start < wanted <= after.end - MIN_CUE_DURATION:
                after.start = wanted        # it can spare the moment, this one cannot
            cue.end = min(wanted, after.start if after else cue.end + 1.0)
        if index + 1 < len(cues) and cue.end > cues[index + 1].start:
            cue.end = cues[index + 1].start
    return [cue for cue in cues if cue.duration > 0.05]


# --------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------

def _srt_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    whole = int(seconds % 60)
    millis = int(round((seconds - int(seconds)) * 1000))
    if millis == 1000:  # rounding can carry
        whole += 1
        millis = 0
    return "%02d:%02d:%02d,%03d" % (hours, minutes, whole, millis)


def _ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    rest = seconds - hours * 3600 - minutes * 60
    return "%d:%02d:%05.2f" % (hours, minutes, rest)


def write_srt(cues: Sequence[Cue], path) -> None:
    """Deliverable subtitle file: UTF-8, LF line endings, two lines per cue."""
    parts = []
    for index, cue in enumerate(cues, start=1):
        parts.append(
            "%d\n%s --> %s\n%s\n"
            % (index, _srt_time(cue.start), _srt_time(cue.end),
               escaping.srt_text(cue.text))
        )
    plat.write_text(path, "\n".join(parts), newline="\n")


def _ass_colour(hex_rgb: str, alpha: int = 0) -> str:
    """``#RRGGBB`` -> ASS ``&HAABBGGRR``."""
    value = hex_rgb.lstrip("#")
    red, green, blue = value[0:2], value[2:4], value[4:6]
    return "&H%02X%s%s%s" % (alpha, blue.upper(), green.upper(), red.upper())


def _ass_lines(cue: Cue, style: Dict) -> List[Tuple[float, float, str]]:
    """A cue as it is burned in: whole, or once per word when the look lights
    the spoken one."""
    lines = [line.upper() for line in cue.lines] if style.get("upper") else cue.lines
    active = style.get("active")
    if not active:
        return [(cue.start, cue.end, escaping.ass_escape("\n".join(lines)))]
    lit = "{\\1c%s&}" % _ass_colour(active)
    plain = "{\\1c%s&}" % _ass_colour(style["colour"])
    shown = []
    for spoken, timing in enumerate(word_timings(cue)):
        index, rows = 0, []
        for line in lines:
            words = []
            for word in line.split():
                word = escaping.ass_escape(word)
                words.append(lit + word + plain if index == spoken else word)
                index += 1
            rows.append(" ".join(words))
        shown.append((timing["start"], timing["end"], "\\N".join(rows)))
    return shown


def write_ass(cues: Sequence[Cue], path, style: Dict, width: int, height: int) -> None:
    """Burn-in subtitle file.

    Written by hand rather than letting FFmpeg convert the SRT, so the script
    resolution matches the video and font sizes are real pixels instead of
    libass's default 384x288 guess.
    """
    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: %d" % width,
        "PlayResY: %d" % height,
        "WrapStyle: 2",            # no automatic wrapping: we wrapped already
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        "Style: Caption,%s,%d,%s,%s,%s,%s,%d,0,0,0,100,100,0,0,3,%d,0,%d,%d,%d,%d,1"
        % (
            style["family"],
            int(style["size"]),
            _ass_colour(style["colour"]),
            _ass_colour(style["colour"]),
            _ass_colour(style["box_colour"]),
            _ass_colour(style["box_colour"], style.get("box_alpha", 0x28)),
            -1 if style.get("bold", True) else 0,
            int(style.get("box_padding", 22)),
            1 if style.get("align") == "left" else 2,
            int(style["margin_h"]),
            int(style["margin_h"]),
            int(style["margin_v"]),
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text",
    ]
    for cue in cues:
        for start, end, text in _ass_lines(cue, style):
            header.append("Dialogue: 0,%s,%s,Caption,,0,0,0,,%s"
                          % (_ass_time(start), _ass_time(end), text))
    plat.write_text(path, "\n".join(header) + "\n", newline="\n")


# --------------------------------------------------------------------------
# Reading back (QA)
# --------------------------------------------------------------------------

_SRT_TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


def parse_srt(path) -> List[Cue]:
    """Read an SRT back. Raises ``ValueError`` on anything malformed."""
    text = Path(path).read_text(encoding="utf-8")
    cues = []
    blocks = re.split(r"\n\s*\n", text.strip())
    for block in blocks:
        lines = [line for line in block.splitlines() if line.strip() != ""]
        if len(lines) < 2:
            raise ValueError("truncated SRT block: %r" % block[:60])
        match = _SRT_TIME_RE.search(lines[1] if lines[0].strip().isdigit() else lines[0])
        if not match:
            raise ValueError("no timing line in SRT block: %r" % block[:60])
        numbers = [int(group) for group in match.groups()]
        start = numbers[0] * 3600 + numbers[1] * 60 + numbers[2] + numbers[3] / 1000.0
        end = numbers[4] * 3600 + numbers[5] * 60 + numbers[6] + numbers[7] / 1000.0
        body = lines[2:] if lines[0].strip().isdigit() else lines[1:]
        cues.append(Cue(start, end, body))
    return cues


# --------------------------------------------------------------------------
# Word timings
# --------------------------------------------------------------------------

def word_timings(cue: "Cue") -> List[Dict]:
    """Split a cue across its words, proportionally to their length.

    No engine reports where a word starts. The motion engine's pops use the
    times faster-whisper measured when it is installed; this one is always an
    estimate, stated as such in the render report. They are good enough for a
    word-by-word highlight because the cue itself sits on measured audio: the
    highlight can drift inside a cue, never across one.
    """
    words = [word for line in cue.lines for word in line.split() if word]
    if not words:
        return []
    weights = [float(len(word) + 1) for word in words]
    total = sum(weights)
    timings = []  # type: List[Dict]
    cursor = cue.start
    for word, weight in zip(words, weights):
        share = cue.duration * (weight / total)
        end = min(cue.end, cursor + share)
        timings.append({"text": word, "start": round(cursor, 6), "end": round(end, 6)})
        cursor = end
    timings[-1]["end"] = round(cue.end, 6)
    return timings


# --------------------------------------------------------------------------
# Pops: one to three words at a time
# --------------------------------------------------------------------------

# Words a pop may never end on: they announce the next word, so a cut after
# one leaves the viewer holding half a thought.
WEAK_ENDINGS = frozenset(
    # articles, determiners
    "le la les l un une des du ce cet cette ces mon ton son ma ta sa mes tes "
    "ses notre votre leur nos vos leurs chaque quel quelle quels quelles "
    "tout toute tous toutes the a an my your his her our their this these "
    # prepositions
    "\u00e0 au aux de d en dans sur sous par pour avec sans vers chez entre "
    "depuis avant apr\u00e8s contre d\u00e8s of to in on at for with by from into "
    # subject and clitic pronouns, negation
    "je j tu il elle ils elles nous vous ne n se s me m te t y qu".split()
)
# Endings that are only a pity: conjunctions and little auxiliaries.
SOFT_ENDINGS = frozenset(
    "et ou mais donc car que qui si est sont a as ont ai es c'est plus tr\u00e8s "
    "bien pas and or but is are that which".split()
)

MAX_POP_WORDS = 3
# Shorter than this and a pop is a flicker.
MIN_POP_SECONDS = 0.35
# The last pop of a block stays up a beat after the voice stops.
POP_FLOOR = 64               # px, what a phone still reads at arm's length
POP_LINGER = 0.25

_CLOSERS = re.compile(r"^[:;!?.,\u00bb)\u2026%\u20ac]+$")
_PAUSES = {",": 2.5, ";": 5.0, ":": 5.0, ".": 6.0, "!": 6.0, "?": 6.0, "\u2026": 6.0}


class Pop(object):
    """A caption chunk: its words, each with the time it is spoken."""

    def __init__(self, scene: str, start: float, end: float,
                 words: Sequence[Dict], size: int):
        self.scene = scene
        self.start = float(start)
        self.end = float(end)
        self.words = list(words)
        self.size = int(size)

    @property
    def text(self) -> str:
        return " ".join(word["text"] for word in self.words)


def pop_tokens(text: str) -> List[str]:
    """Words, with French's detached punctuation glued to the word it closes."""
    tokens = []  # type: List[str]
    opening = ""
    for piece in text.split():
        if tokens and _CLOSERS.match(piece):
            tokens[-1] += "\u00a0" + piece
        elif piece == "\u00ab":
            opening = piece + "\u00a0"
        else:
            tokens.append(opening + piece)
            opening = ""
    return tokens


def _bare(token: str) -> str:
    return re.sub(r"[^\w'\u2019-]", "", token).lower().replace("\u2019", "'")


def _pause(token: str) -> float:
    return _PAUSES.get(token.rstrip("\u00bb\")\u00a0")[-1:], 0.0)


def ends_weakly(token: str) -> bool:
    """Whether a pop ending on this word would leave the phrase hanging."""
    return _bare(token) in WEAK_ENDINGS and not _pause(token)


def chunk_words(tokens: Sequence[str], seconds: Sequence[float], fits) -> List[int]:
    """Where to cut a spoken block, as the end index of each pop.

    The cheapest partition wins. Ending on an article or a preposition costs
    more than anything else, then running past a punctuation mark, then a pop
    too short to be read; two words is the size that reads best. The three-word
    limit is strict, so avoiding weak endings is best effort for linking phrases.
    """
    count = len(tokens)
    best = [0.0] + [float("inf")] * count
    previous = [0] * (count + 1)
    for end in range(1, count + 1):
        for size in range(1, MAX_POP_WORDS + 1):
            start = end - size
            if start < 0:
                break
            chunk = tokens[start:end]
            if size > 1 and not fits(chunk):
                break
            cost = {1: 1.4, 2: 0.0, 3: 0.4}.get(size, 60.0)
            if size == 1 and len(_bare(chunk[0])) >= 8:
                cost = 0.3
            last = chunk[-1]
            if end < count and ends_weakly(last):
                cost += 100.0
            elif end < count and _bare(last) in SOFT_ENDINGS and not _pause(last):
                cost += 2.5
            cost += 5.0 * sum(1 for token in chunk[:-1] if _pause(token))
            span = sum(seconds[start:end])
            if span < MIN_POP_SECONDS:
                cost += 12.0 * (MIN_POP_SECONDS - span) / MIN_POP_SECONDS
            if best[start] + cost < best[end]:
                best[end] = best[start] + cost
                previous[end] = start
    cuts = []  # type: List[int]
    at = count
    while at > 0:
        cuts.append(at)
        at = previous[at]
    return cuts[::-1]


def build_pops(plan, track, lead_in: float, size: int, min_size: int,
               max_width: float, width_of) -> List[Pop]:
    """Lay the pops on the measured voice blocks.

    ``width_of(words, size)`` measures a chunk with the font it is drawn in; a
    chunk that is a little too wide is set smaller, never below ``min_size``.
    """
    pops = []  # type: List[Pop]
    for scene in plan.scenes:
        block = track.by_scene(scene.id) if track else None
        spoken = block["duration"] if block else scene.voice_duration
        tokens = pop_tokens(scene.voice)
        if not tokens or spoken <= 0:
            continue
        voiced = [len(_bare(token)) + 1.5 for token in tokens]
        pauses = [_pause(token) for token in tokens]
        pauses[-1] = 0.0
        unit = spoken / (sum(voiced) + sum(pauses))
        seconds = [(one + two) * unit for one, two in zip(voiced, pauses)]
        starts = [sum(seconds[:index]) for index in range(len(tokens))]
        stops = [start + size * unit for start, size in zip(starts, voiced)]
        timed = (block or {}).get("words")
        if timed and len(timed) == len(tokens):
            starts = [word["start"] for word in timed]
            stops = [word["end"] for word in timed]
            seconds = [following - start for start, following
                       in zip(starts, starts[1:] + [spoken])]
        origin = voice_origin(scene, lead_in)
        scene_end = scene.start_time + scene.duration

        cuts = chunk_words(tokens, seconds,
                           lambda words: width_of(words, min_size) <= max_width)
        begin = 0
        for cut in cuts:
            words = [
                {"text": tokens[index],
                 "start": origin + starts[index],
                 "end": origin + stops[index]}
                for index in range(begin, cut)
            ]
            chosen = int(size)
            while chosen > min_size and width_of(tokens[begin:cut], chosen) > max_width:
                chosen = max(min_size, chosen - 2)
            # One long word in a wide face: smaller, but never under the floor.
            while chosen > POP_FLOOR and width_of(tokens[begin:cut], chosen) > max_width:
                chosen -= 2
            end = (origin + starts[cut] if cut < len(tokens)
                   else min(origin + spoken + POP_LINGER, scene_end))
            pops.append(Pop(scene.id, words[0]["start"], end, words, chosen))
            begin = cut
    # Scenes overlap for the length of a transition; captions never do.
    for index in range(len(pops) - 1):
        pops[index].end = min(pops[index].end, pops[index + 1].start)
    return [pop for pop in pops if pop.end - pop.start > 0.03]
