"""Four sounds, synthesised here: whoosh, pop, click, tick; each look has its own four.

No sample library, no licence, no download. Each clip is a few lines of
arithmetic over a seeded noise source, written once to a WAV and reused.

Levels are set where they are made. The loudest 400 ms of a clip (the window
"momentary loudness" is defined on) is brought to :data:`BED_LUFS`, unless that
would push its peak past :data:`MAX_PEAK_DB`; the mix then ducks the whole bed
under the narration. See :func:`democut.motion.build_soundtrack`.
"""

from __future__ import annotations

import array
import math
import random
import sys
import wave
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

RATE = 48000
BED_LUFS = -20.0
MAX_PEAK_DB = -9.0
VERSION = 1

# The sound a visual event makes, and how loud against the kit's level (dB).
# Caption pops and camera punches are silent: they come every half second.
CUES = {
    "cut": ("whoosh", 0.0),
    "whip-pan": ("whoosh", -1.0),
    "zoom-punch": ("whoosh", -4.0),
    "sticker": ("pop", 0.0),
    "emoji": ("pop", -3.0),
    "image": ("pop", -1.0),
    "logo": ("pop", -3.0),
    "pill": ("pop", -2.0),
    "click": ("click", 0.0),
    "counter": ("tick", 0.0),
    "row": ("tick", -7.0),
    # The looks' own transitions.
    "ink-pass": ("whoosh", -2.0),
    "sheet": ("whoosh", -1.0),
    "hard-cut": ("whoosh", -1.0),
    "column-shift": ("whoosh", -3.0),
    "pixel-dissolve": ("whoosh", -3.0),
    "glitch": ("whoosh", -2.0),
    "ball-roll": ("whoosh", -2.0),
    "squash": ("whoosh", -3.0),
    "panel-rise": ("whoosh", -4.0),
    "page-wipe": ("whoosh", -3.0),
    "detail-zoom": ("whoosh", -3.0),
    "sheet-slide": ("whoosh", -2.0),
    "photo-slap": ("pop", 0.0),
    "tape-rip": ("whoosh", 0.0),
    "slab-wipe": ("whoosh", 0.0),
    "flash": ("whoosh", -2.0),
    "panel-slam": ("whoosh", 0.0),
    "focus-flash": ("whoosh", -2.0),
    "dissolve": ("whoosh", -5.0),
    "letterbox": ("whoosh", -3.0),
}


def _whoosh(rng: random.Random) -> List[float]:
    """Noise through a band-pass whose centre sweeps up, then down."""
    total = int(0.36 * RATE)
    low = band = 0.0
    out = []
    for index in range(total):
        u = index / float(total)
        centre = 350.0 + 3400.0 * math.sin(math.pi * min(1.0, u * 1.15)) ** 2
        f = 2.0 * math.sin(math.pi * centre / RATE)
        high = rng.uniform(-1.0, 1.0) - low - 0.55 * band
        band += f * high
        low += f * band
        out.append(band * math.sin(math.pi * u ** 0.62) ** 2)
    return out


def _pop(rng: random.Random) -> List[float]:
    """A cork: a sine falling from 900 to 170 Hz in a twentieth of a second."""
    total, phase, out = int(0.13 * RATE), 0.0, []
    for index in range(total):
        t = index / float(RATE)
        phase += 2.0 * math.pi * (170.0 + 730.0 * math.exp(-t / 0.018)) / RATE
        attack = min(1.0, t / 0.0015)
        out.append(attack * math.exp(-t / 0.030) * math.sin(phase)
                   + 0.25 * math.exp(-t / 0.002) * rng.uniform(-1.0, 1.0))
    return out


def _click(rng: random.Random) -> List[float]:
    """A mouse button: down, and up 55 ms later."""
    out = [0.0] * int(0.10 * RATE)
    for start, level in ((0.0, 1.0), (0.055, 0.55)):
        for index in range(int(0.02 * RATE)):
            t = index / float(RATE)
            out[int(start * RATE) + index] += level * (
                math.exp(-t / 0.0016) * rng.uniform(-1.0, 1.0)
                + 0.6 * math.exp(-t / 0.004) * math.sin(2 * math.pi * 2100 * t))
    return out


def _tick(rng: random.Random) -> List[float]:
    """A counter's ratchet."""
    return [math.exp(-index / (0.0035 * RATE))
            * (math.sin(2 * math.pi * 3200 * index / RATE) + 0.2 * rng.uniform(-1, 1))
            for index in range(int(0.03 * RATE))]


Sound = Callable[[random.Random], List[float]]
KIT = {"whoosh": _whoosh, "pop": _pop, "click": _click,
       "tick": _tick}  # type: Dict[str, Sound]


# -- the looks' kits -------------------------------------------------------
#
# Three makers cover them: air moving, something struck, and a rattle of small
# contacts (paper, tape, a pencil). A mood is the same four events in another
# material.

def air(length: float, low: float, high: float, q: float = 0.55, skew: float = 0.62,
        fall: bool = True) -> Sound:
    """Band-passed noise whose centre goes from ``low`` to ``high`` and back."""
    def make(rng: random.Random) -> List[float]:
        total = int(length * RATE)
        slow = band = 0.0
        out = []
        for index in range(total):
            u = index / float(total)
            sweep = math.sin(math.pi * u) ** 2 if fall else u * u
            f = 2.0 * math.sin(math.pi * (low + (high - low) * sweep) / RATE)
            fast = rng.uniform(-1.0, 1.0) - slow - q * band
            band += f * fast
            slow += f * band
            out.append(band * math.sin(math.pi * u ** skew) ** 2)
        return out
    return make


def strike(start: float, end: float, decay: float, length: float, noise: float = 0.2,
           square: bool = False, glide: float = 0.02, repeat: Sequence[float] = (0.0,)) -> Sound:
    """A tone that glides from ``start`` to ``end`` Hz and dies away."""
    def make(rng: random.Random) -> List[float]:
        out = [0.0] * (int(length * RATE) + int(max(repeat) * RATE) + 1)
        for turn, offset in enumerate(repeat):
            phase = 0.0
            for index in range(int(length * RATE)):
                t = index / float(RATE)
                phase += 2.0 * math.pi * (end + (start - end) * math.exp(-t / glide)) / RATE
                tone = math.sin(phase)
                if square:
                    tone = 0.6 if tone > 0 else -0.6
                out[int(offset * RATE) + index] += (0.75 ** turn) * min(1.0, t / 0.001) * (
                    math.exp(-t / decay) * tone
                    + noise * math.exp(-t / 0.003) * rng.uniform(-1.0, 1.0))
        return out
    return make


def rattle(length: float, grains: int, bright: float, grain: float = 0.004) -> Sound:
    """Many small contacts: a sheet handled, tape torn, a pencil on paper."""
    def make(rng: random.Random) -> List[float]:
        total = int(length * RATE)
        out = [0.0] * total
        for _ in range(grains):
            start = int(rng.random() ** 0.9 * total * 0.92)
            level, before = rng.uniform(0.25, 1.0), 0.0
            level *= math.sin(math.pi * (start / float(total)) ** 0.7) + 0.15
            for index in range(min(int(grain * 4 * RATE), total - start)):
                value = rng.uniform(-1.0, 1.0)
                shaped = value - bright * before
                before = value
                out[start + index] += level * shaped * math.exp(-index / (grain * RATE))
        return out
    return make


def coin(rng: random.Random) -> List[float]:
    """Two square notes, the second a fourth higher."""
    first = strike(988, 988, 0.05, 0.06, 0.0, True)(rng)
    return first + strike(1319, 1319, 0.11, 0.22, 0.0, True)(rng)


MOODS = {
    "paper": {"whoosh": rattle(0.34, 150, 0.45), "pop": strike(210, 90, 0.05, 0.14, 0.7),
              "click": strike(1500, 900, 0.004, 0.03, 0.9), "tick": rattle(0.05, 9, 0.8, 0.002)},
    "dry": {"whoosh": strike(420, 160, 0.012, 0.06, 1.0), "pop": strike(980, 760, 0.018, 0.08),
            "click": strike(2200, 2000, 0.006, 0.04), "tick": strike(1500, 1500, 0.004, 0.03)},
    "chip": {"whoosh": strike(1400, 110, 0.12, 0.24, 0.0, True, 0.07), "pop": coin,
             "click": strike(660, 1320, 0.03, 0.07, 0.0, True, 0.01),
             "tick": strike(880, 880, 0.01, 0.03, 0.0, True)},
    "clay": {"whoosh": air(0.34, 160, 900, 0.9), "pop": strike(170, 560, 0.05, 0.16, 0.05),
             "click": strike(300, 620, 0.02, 0.07, 0.1), "tick": strike(420, 700, 0.01, 0.04, 0.0)},
    "hushed": {"whoosh": air(0.52, 500, 2100, 1.2, 0.8), "pop": strike(330, 294, 0.11, 0.32, 0.03),
               "click": strike(520, 392, 0.02, 0.08, 0.1), "tick": rattle(0.05, 5, 0.3, 0.003)},
    "drafting": {"whoosh": rattle(0.38, 320, 0.92, 0.0016), "pop": strike(1250, 880, 0.02, 0.09),
                 "click": strike(2600, 1900, 0.005, 0.04, 0.6, repeat=(0.0, 0.03)),
                 "tick": strike(3000, 2400, 0.003, 0.02, 0.8)},
    "scissors": {"whoosh": rattle(0.32, 420, 0.7, 0.0022), "pop": strike(240, 100, 0.03, 0.12, 1.0),
                 "click": strike(4200, 3100, 0.012, 0.06, 0.7, repeat=(0.0, 0.07)),
                 "tick": rattle(0.05, 10, 0.85, 0.002)},
    "newsroom": {"whoosh": air(0.26, 300, 5200, 0.4, 0.5), "pop": strike(190, 62, 0.09, 0.24, 0.6),
                 "click": strike(1700, 1100, 0.006, 0.04, 1.0, repeat=(0.0, 0.045)),
                 "tick": strike(1900, 1500, 0.004, 0.03, 0.8)},
    "taiko": {"whoosh": air(0.24, 260, 4300, 0.35, 1.4, False),
              "pop": strike(150, 64, 0.12, 0.36, 0.5), "click": strike(1900, 1750, 0.02, 0.09, 0.4),
              "tick": strike(620, 410, 0.015, 0.06, 0.5)},
    "projector": {"whoosh": air(0.62, 120, 620, 0.9, 0.9), "pop": strike(120, 58, 0.10, 0.30, 0.1),
                  "click": strike(1200, 700, 0.005, 0.03, 1.0, repeat=(0.0, 0.05)),
                  "tick": strike(900, 600, 0.004, 0.025, 0.7)},
}  # type: Dict[str, Dict[str, Sound]]


def _level(samples: Sequence[float]) -> List[float]:
    window = int(0.4 * RATE)
    energy = sum(value * value for value in samples[:window])
    # -0.691 dB is the offset BS.1770 gives a mean square; its K weighting is
    # left out, which is close enough to set the level of a sound effect.
    loudness = -0.691 + 10.0 * math.log10(max(1e-12, energy / window))
    peak = max(abs(value) for value in samples) or 1.0
    gain = min(10 ** ((BED_LUFS - loudness) / 20.0), 10 ** (MAX_PEAK_DB / 20.0) / peak)
    return [value * gain for value in samples]


def render_kit(directory, mood: str = "") -> Dict[str, Path]:
    """Write the kit, or a look's, as WAV files, or reuse the ones already there."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    paths = {}
    for sound, make in (MOODS[mood] if mood else KIT).items():
        name = "%s-%s" % (mood, sound) if mood else sound
        path = directory / ("%s-v%d.wav" % (name, VERSION))
        paths[sound] = path
        if path.is_file():
            continue
        write_wav(path, _level(make(random.Random("democut-" + name))))
    return paths


def _pcm(samples: Sequence[float]) -> bytes:
    data = array.array("h", (int(max(-1.0, min(1.0, value)) * 32767) for value in samples))
    if sys.byteorder == "big":
        data.byteswap()
    return data.tobytes()


def write_wav(path: Path, samples: Sequence[float]) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(RATE)
        handle.writeframes(_pcm(samples))


def read_wav(path) -> array.array:
    """The samples of a 16-bit mono WAV."""
    with wave.open(str(path), "rb") as handle:
        data = array.array("h")
        data.frombytes(handle.readframes(handle.getnframes()))
    if sys.byteorder == "big":
        data.byteswap()
    return data


def cue_list(events: Sequence[Dict], level_db: float = 0.0) -> List[Dict]:
    """Which sound plays when, for the events that make one, and how loud."""
    cues = []  # type: List[Dict]
    for event in events:
        sound = CUES.get(event["kind"])
        if not sound:
            continue
        name, gain = sound
        # A whoosh peaks a sixth of a second in: start early so it lands on
        # the frame that moves.
        at = max(0.0, event["at"] - (0.08 if name == "whoosh" else 0.0))
        repeat = 6 if event["kind"] == "counter" else 1
        for index in range(repeat):
            cues.append({"at": round(at + index * 0.085, 4), "sound": name,
                         "gain_db": gain + level_db, "event": event["kind"]})
    return cues


def bed(cues: Sequence[Dict], total: float, kit: Dict[str, Path], path) -> Optional[Path]:
    """Lay the cues on one silent track as long as the video."""
    if not cues:
        return None
    clips = {name: read_wav(source) for name, source in kit.items()}
    track = [0.0] * int(math.ceil(total * RATE))
    for cue in cues:
        gain = 10 ** (cue["gain_db"] / 20.0) / 32768.0
        start = int(cue["at"] * RATE)
        for index, value in enumerate(clips[cue["sound"]]):
            if start + index >= len(track):
                break
            track[start + index] += value * gain
    write_wav(Path(path), track)
    return Path(path)


def envelope(path, bars: int) -> List[float]:
    """A waveform as ``bars`` heights between 0 and 1, for the timeline strip."""
    samples = read_wav(path)
    size = max(1, len(samples) // bars)
    peaks = [max((abs(value) for value in samples[index * size:(index + 1) * size:16]),
                 default=0) for index in range(bars)]
    top = float(max(peaks) or 1)
    return [round(peak / top, 2) for peak in peaks]
