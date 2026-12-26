"""What was really said, and when: transcription, alignment, word error rate.

faster-whisper runs locally, in its own environment (``venvs.py``), and is
optional. It serves two purposes that must not be confused:

* **timing** -- the script is known, whisper says when each of its words is
  heard, and the captions land on them instead of on an estimate;
* **judging** -- QA transcribes the exported mix and counts what a listener
  would not get. The judge is never shown the script.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from democut import cache as cache_module
from democut import venvs

DEFAULT_MODEL = "small"
MODELS = ("base", "small", "medium")
# Below this share of its letters heard, a word's own time is not trusted.
HEARD_ENOUGH = 0.5


def model_name() -> str:
    return os.environ.get("DEMOCUT_WHISPER_MODEL") or DEFAULT_MODEL


def available() -> bool:
    return venvs.python_for("whisper") is not None


def transcribe(files: Sequence, language: str, work_dir, cache=None) -> List[List[Dict]]:
    """The timed words of each file. Raises ``venvs.VenvError`` when it cannot."""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    found = [None] * len(files)  # type: List[Optional[List[Dict]]]
    keys = []
    for index, path in enumerate(files):
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        keys.append(cache_module.content_key(
            {"audio": digest, "model": model_name(), "language": language}))
        slot = work_dir / ("words-%s.json" % keys[index])
        if cache and cache.fetch("words", "w", keys[index], ".json", slot):
            found[index] = json.loads(slot.read_text(encoding="utf-8"))
    missing = [index for index, words in enumerate(found) if words is None]
    if missing:
        answer = venvs.run_worker("whisper", {
            "model": model_name(), "language": language,
            "files": [str(files[index]) for index in missing]}, work_dir)
        for index, heard in zip(missing, answer["files"]):
            found[index] = heard["words"]
            if cache:
                slot = work_dir / ("words-%s.json" % keys[index])
                slot.write_text(json.dumps(heard["words"], ensure_ascii=False),
                                encoding="utf-8")
                cache.store("words", "w", keys[index], ".json", slot)
    return [words or [] for words in found]


# --------------------------------------------------------------------------
# Words as they sound
# --------------------------------------------------------------------------

_FR_UNITS = ("zero un deux trois quatre cinq six sept huit neuf dix onze douze treize "
             "quatorze quinze seize dix-sept dix-huit dix-neuf").split()
_FR_TENS = {2: "vingt", 3: "trente", 4: "quarante", 5: "cinquante", 6: "soixante"}
_EN_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen "
             "fourteen fifteen sixteen seventeen eighteen nineteen").split()
_EN_TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty", 6: "sixty",
            7: "seventy", 8: "eighty", 9: "ninety"}


def _french(value: int) -> str:
    if value < 20:
        return _FR_UNITS[value]
    if value < 70:
        ten, unit = divmod(value, 10)
        return _FR_TENS[ten] + ("" if not unit else " et un" if unit == 1
                                else " " + _FR_UNITS[unit])
    if value < 80:
        return "soixante " + ("et onze" if value == 71 else _FR_UNITS[value - 60])
    if value < 100:
        return "quatre vingt" + ("" if value == 80 else " " + _FR_UNITS[value - 80])
    if value < 1000:
        hundreds, rest = divmod(value, 100)
        return (("" if hundreds == 1 else _FR_UNITS[hundreds] + " ") + "cent"
                + (" " + _french(rest) if rest else ""))
    thousands, rest = divmod(value, 1000)
    return (("" if thousands == 1 else _french(thousands) + " ") + "mille"
            + (" " + _french(rest) if rest else ""))


def _english(value: int) -> str:
    if value < 20:
        return _EN_UNITS[value]
    if value < 100:
        ten, unit = divmod(value, 10)
        return _EN_TENS[ten] + (" " + _EN_UNITS[unit] if unit else "")
    if value < 1000:
        hundreds, rest = divmod(value, 100)
        return _EN_UNITS[hundreds] + " hundred" + (" " + _english(rest) if rest else "")
    thousands, rest = divmod(value, 1000)
    return _english(thousands) + " thousand" + (" " + _english(rest) if rest else "")


def spell_number(value: int, language: str) -> str:
    """A number the way it is said; digits stay digits past a million."""
    if value >= 1000000 or language[:2] not in ("fr", "en"):
        return str(value)
    return _french(value) if language.startswith("fr") else _english(value)


def words_of(text: str, language: str = "fr") -> List[str]:
    """Comparable words: no case, accent, punctuation; numbers spelled out.

    Whisper writes "62 %" where the script says "soixante-deux pour cent", and
    a listener hears no difference. Accents go too: "a" and "à" are one sound.
    """
    french = language.startswith("fr")
    text = re.sub(r"(?<=\d)[   ](?=\d{3}\b)", "", text)
    text = re.sub(r"(\d)[.,](\d)", r"\1 %s \2" % ("virgule" if french else "point"), text)
    text = text.replace("%", " pour cent " if french else " percent ")
    text = re.sub(r"\d+", lambda found: " %s " % spell_number(int(found.group()), language), text)
    text = text.replace("œ", "oe").replace("æ", "ae")
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    return re.findall(r"[a-z0-9]+", text)


def word_errors(expected: Sequence[str], heard: Sequence[str]) -> int:
    """Substitutions + omissions + insertions, spelling of compounds aside.

    "Démo cut" for "DemoCut" is the same sound cut elsewhere: up to three
    words on one side may stand for one on the other at no cost.
    """
    rows, columns = len(expected), len(heard)
    best = [[0] * (columns + 1) for _ in range(rows + 1)]
    for row in range(rows + 1):
        for column in range(columns + 1):
            if not row or not column:
                best[row][column] = row + column
                continue
            cost = min(best[row - 1][column] + 1, best[row][column - 1] + 1,
                       best[row - 1][column - 1]
                       + (expected[row - 1] != heard[column - 1]))
            for size in (2, 3):
                if row >= size and "".join(expected[row - size:row]) == heard[column - 1]:
                    cost = min(cost, best[row - size][column - 1])
                if column >= size and "".join(heard[column - size:column]) == expected[row - 1]:
                    cost = min(cost, best[row - 1][column - size])
            best[row][column] = cost
    return best[rows][columns]


def misheard(expected: Sequence[str], heard: Sequence[str]) -> List[int]:
    """Which expected words came back as something else, by position."""
    lost = []  # type: List[int]
    matcher = SequenceMatcher(None, expected, heard, autojunk=False)
    for tag, start, stop, begin, end in matcher.get_opcodes():
        if tag != "equal" and "".join(expected[start:stop]) != "".join(heard[begin:end]):
            lost.extend(range(start, stop))
    return lost


def word_error_rate(script: str, transcript: str, language: str = "fr") -> float:
    expected = words_of(script, language)
    if not expected:
        return 0.0
    return word_errors(expected, words_of(transcript, language)) / float(len(expected))


# --------------------------------------------------------------------------
# Alignment
# --------------------------------------------------------------------------

def align(tokens: Sequence[str], heard: Sequence[Dict], duration: float,
          language: str = "fr") -> Tuple[List[Dict], float]:
    """When each token of the script is said, and the share really heard.

    Works on letters rather than words, so a compound cut elsewhere, an elision
    or a number written in digits still lines up. A token whisper did not get is
    placed between its neighbours and marked ``heard: False``.
    """
    letters, owner = [], []  # type: List[str], List[int]
    for index, token in enumerate(tokens):
        for letter in "".join(words_of(token, language)):
            letters.append(letter)
            owner.append(index)
    spoken, times = [], []  # type: List[str], List[Tuple[float, float]]
    for word in heard:
        said = "".join(words_of(word["text"], language))
        step = (word["end"] - word["start"]) / float(max(1, len(said)))
        for at, letter in enumerate(said):
            spoken.append(letter)
            times.append((word["start"] + at * step, word["start"] + (at + 1) * step))

    size = [max(1, owner.count(index)) for index in range(len(tokens))]
    matched = [[] for _ in tokens]  # type: List[List[Tuple[int, Tuple[float, float]]]]
    first = [owner.index(index) if index in owner else 0 for index in range(len(tokens))]
    for block in SequenceMatcher(None, letters, spoken, autojunk=False).get_matching_blocks():
        for offset in range(block.size):
            index = owner[block.a + offset]
            matched[index].append((block.a + offset - first[index], times[block.b + offset]))

    timed = []  # type: List[Dict]
    for index in range(len(tokens)):
        found = matched[index]
        if len(found) < HEARD_ENOUGH * size[index] or not found:
            timed.append({"start": None, "end": None, "heard": False})
            continue
        (head, (start, _)), (tail, (_, end)) = found[0], found[-1]
        letter = max(0.0, end - start) / float(max(1, tail - head + 1))
        timed.append({"start": max(0.0, start - head * letter),
                      "end": min(duration, end + (size[index] - 1 - tail) * letter),
                      "heard": True})
    share = sum(1 for item in timed if item["heard"]) / float(max(1, len(timed)))
    _fill(timed, size, duration)
    return timed, share


def _fill(timed: List[Dict], size: Sequence[int], duration: float) -> None:
    """Place the tokens nobody heard between those that were, by length."""
    index = 0
    while index < len(timed):
        if timed[index]["heard"]:
            index += 1
            continue
        stop = index
        while stop < len(timed) and not timed[stop]["heard"]:
            stop += 1
        left = timed[index - 1]["end"] if index else 0.0
        right = timed[stop]["start"] if stop < len(timed) else duration
        unit = max(0.0, right - left) / float(sum(size[index:stop]))
        for at in range(index, stop):
            timed[at]["start"] = left
            left += size[at] * unit
            timed[at]["end"] = left
        index = stop
    # Rounding and whisper's own overlaps must never make time run backwards.
    floor = 0.0
    for item in timed:
        item["start"] = round(min(duration, max(floor, item["start"])), 3)
        item["end"] = round(min(duration, max(item["start"], item["end"])), 3)
        floor = item["start"]


def spans(blocks: Sequence[Tuple[str, Sequence[str]]], heard: Sequence[Dict],
          duration: float, language: str = "fr") -> Dict[str, Optional[Tuple[float, float]]]:
    """Where each scene's line lies in one long take, or None if it is not there.

    Cuts fall in the silence between two lines, never inside a word.
    """
    tokens, scene_of = [], []  # type: List[str], List[int]
    for index, (_, words) in enumerate(blocks):
        tokens.extend(words)
        scene_of.extend([index] * len(words))
    timed, _ = align(tokens, heard, duration, language)
    found = []  # type: List[Optional[List[float]]]
    for index, (_, words) in enumerate(blocks):
        mine = [timed[at] for at in range(len(tokens)) if scene_of[at] == index]
        known = [item for item in mine if item["heard"]]
        if not known or len(known) < HEARD_ENOUGH * len(mine):
            found.append(None)
            continue
        lead = mine.index(known[0])
        trail = len(mine) - 1 - max(at for at, item in enumerate(mine) if item["heard"])
        begin, end = known[0]["start"], known[-1]["end"]
        # Words said but misheard at either end belong to the line too.
        before = [word for word in heard if word["end"] <= begin + 0.02][-lead:] if lead else []
        after = [word for word in heard if word["start"] >= end - 0.02][:trail] if trail else []
        found.append([before[0]["start"] if before else begin,
                      after[-1]["end"] if after else end])
    cuts = {}  # type: Dict[str, Optional[Tuple[float, float]]]
    for index, (name, _) in enumerate(blocks):
        span = found[index]
        if span is None:
            cuts[name] = None
            continue
        earlier = [item[1] for item in found[:index] if item]
        later = [item[0] for item in found[index + 1:] if item]
        floor = max(earlier) if earlier else 0.0
        ceiling = min(later) if later else duration
        begin = max(span[0], floor)
        end = min(span[1], max(ceiling, begin))
        cuts[name] = (max(begin - 0.08, (floor + begin) / 2.0 if earlier else 0.0),
                      min(end + 0.18, (end + ceiling) / 2.0 if later else duration))
    return cuts
