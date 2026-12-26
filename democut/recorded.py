"""The user's own voice: clean a phone recording and cut it to the scenes.

Two ways in, both local:

* ``--voice-file take.m4a`` -- one recording of the whole script, read in order.
  Whisper finds each line in it, so faster-whisper is required;
* ``--voice-dir takes/`` -- one file per scene, ``<scene-id>.m4a``. Works with
  nothing installed; whisper, when present, only sharpens the captions.

``python -m democut script <plan>`` writes the text to read. The recording is
never modified: everything happens on copies in the work directory.
"""

from __future__ import annotations

import array
import contextlib
import math
import sys
import wave
from pathlib import Path
from typing import Dict, List, Optional

from democut import captions, ffmpeg, speech, venvs
from democut.voice import (AUDIO_SUFFIXES, SAMPLE_RATE, FilesEngine, VoiceUnavailable,
                           wav_duration)

CLEAN_VERSION = 2
MAX_PAUSE = 0.32

# In this order: rumble and handling noise, then a denoise gentle enough not to
# warble, sibilants, an even level, and the export's loudness.
CLEANING = (
    "highpass=f=80",
    "afftdn=nr=10:nf=-40:tn=1",
    "deesser=i=0.35:m=0.5:f=0.5",
    "acompressor=threshold=-20dB:ratio=3:attack=8:release=140:makeup=2",
    "loudnorm=I=-16:TP=-1.5:LRA=7",
)
# What counts as silence sits just above the room's own noise, and between these
# two whatever the microphone: a soft word ending lives around -30 dB.
QUIETEST_DB, LOUDEST_DB = -50.0, -34.0
ROOM_MARGIN_DB = 5.0


def silence_level(wav) -> float:
    """The level, in dB, under which this recording holds only its room."""
    with contextlib.closing(wave.open(str(wav), "rb")) as handle:
        rate = handle.getframerate()
        samples = array.array("h", handle.readframes(handle.getnframes()))
    if sys.byteorder == "big":
        samples.byteswap()
    step = max(1, rate // 20)
    peaks = sorted(max(abs(value) for value in samples[at:at + step])
                   for at in range(0, len(samples), step))
    if not peaks:
        return QUIETEST_DB
    room = 20 * math.log10(max(1, peaks[len(peaks) // 10]) / 32768.0)
    return min(LOUDEST_DB, max(QUIETEST_DB, room + ROOM_MARGIN_DB))


def trim_chain(level: float) -> str:
    """Both ends cut close, the pauses inside capped."""
    return (
        "silenceremove=start_periods=1:start_silence=0.03:start_threshold=%.1fdB:"
        "stop_periods=-1:stop_duration=%.2f:stop_silence=%.2f:stop_threshold=%.1fdB,"
        "areverse,silenceremove=start_periods=1:start_silence=0.06:start_threshold=%.1fdB,"
        "areverse" % (level, MAX_PAUSE, MAX_PAUSE, level, level))


def clean(source, out_wav) -> float:
    """Clean and trim one recording; returns the level its silences sit under."""
    out_wav = Path(out_wav)
    whole = out_wav.with_name(out_wav.stem + ".whole.wav")
    pcm = ["-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le"]
    ffmpeg.ffmpeg(["-i", str(source), "-vn", "-af",
                   ",".join(CLEANING + ("aresample=%d" % SAMPLE_RATE,))] + pcm + [str(whole)])
    level = silence_level(whole)
    ffmpeg.ffmpeg(["-i", str(whole), "-af", trim_chain(level)] + pcm + [str(out_wav)])
    whole.unlink()
    return level


class RecordedEngine(FilesEngine):
    """A human take, whole or scene by scene."""

    name = "recorded"

    def __init__(self, voice_file=None, voice_dir=None):
        super(RecordedEngine, self).__init__(voice_dir)
        self.file = Path(voice_file) if voice_file else None

    def available(self) -> bool:
        if self.file:
            return self.file.is_file()
        return super(RecordedEngine, self).available()

    def why_unavailable(self) -> str:
        if self.file:
            return "recording not found: %s" % self.file
        if not self.directory:
            return "no recording given (--voice-file take.m4a, or --voice-dir takes/)"
        return super(RecordedEngine, self).why_unavailable()

    def list_voices(self, language):
        return [] if self.file else super(RecordedEngine, self).list_voices(language)

    def find(self, scene_id: str) -> Optional[Path]:
        return self.file if self.file else super(RecordedEngine, self).find(scene_id)

    def synthesize_many(self, jobs, rate, work_dir, language="fr", script=None):
        failed = {}  # type: Dict[str, str]
        if self.file:
            return self._cut_one_take(jobs, Path(work_dir), language, script or jobs)
        for job in jobs:
            source = self.find(job["id"])
            if not source:
                failed[job["id"]] = "no recording named %s%s in %s" % (
                    job["id"], "/".join(AUDIO_SUFFIXES[:3]), self.directory)
                continue
            clean(source, job["wav"])
        return failed

    def _cut_one_take(self, jobs, work_dir, language, script) -> Dict[str, str]:
        if not speech.available():
            raise VoiceUnavailable(
                "one recording for the whole video needs faster-whisper to find each "
                "line in it: python -m democut voices install whisper -- or record one "
                "file per scene and pass --voice-dir")
        take = work_dir / "take.wav"
        level = clean(self.file, take)
        duration = wav_duration(take)
        try:
            heard = speech.transcribe([take], language, work_dir)[0]
        except venvs.VenvError as exc:
            raise VoiceUnavailable(str(exc))
        # The whole script, not only the scenes to redo: a line is found by
        # what surrounds it.
        cuts = speech.spans([(line["id"], captions.pop_tokens(line["text"]))
                             for line in script], heard, duration, language)
        failed = {}  # type: Dict[str, str]
        for job in jobs:
            span = cuts.get(job["id"])
            if span is None:
                failed[job["id"]] = ("this line was not heard in %s -- read the script "
                                     "in order, one take per line" % self.file.name)
                continue
            length = span[1] - span[0]
            ffmpeg.ffmpeg(["-i", str(take), "-af",
                           "atrim=start=%.3f:end=%.3f,asetpts=PTS-STARTPTS,"
                           "afade=t=in:d=0.01,afade=t=out:st=%.3f:d=0.03,%s"
                           % (span[0], span[1], max(0.0, length - 0.03),
                              trim_chain(level)),
                           "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le",
                           str(job["wav"])])
        return failed


# --------------------------------------------------------------------------
# Teleprompter
# --------------------------------------------------------------------------

READING_WORDS_PER_SECOND = 2.9


def teleprompter(plan) -> str:
    """``script.md``: what to say, scene by scene, and how long it may take."""
    lines = ["# %s" % (plan.project), "",
             "One take, in this order, or one file per scene named after it.",
             "Leave a second of silence between lines. If you fluff one, start the take",
             "again: a line said twice in the same recording cannot be cut reliably.", "",
             "Phone 15-20 cm from the mouth, slightly to the side, soft room, no music.", ""]
    total = 0.0
    for number, scene in enumerate(plan.scenes, start=1):
        if not scene.voice:
            continue
        words = len(speech.words_of(scene.voice, plan.language))
        target = words / READING_WORDS_PER_SECOND
        limit = scene.max_duration - scene.tail if scene.max_duration else None
        if limit:
            target = min(target, limit)
        total += target
        lines += ["## %d. %s -- %.1f s%s" % (
            number, scene.id, target,
            " (%.1f s at most)" % limit if limit else ""), "",
            "> " + scene.voice, "",
            "`%s.m4a` -- %d words" % (scene.id, words), ""]
    lines += ["---", "", "About %.0f s of speech. Then, with one recording:" % total, "",
              "    python -m democut render <plan> --out <dir> "
              "--voice-engine recorded --voice-file take.m4a", "",
              "or with one file per scene:", "",
              "    python -m democut render <plan> --out <dir> "
              "--voice-engine recorded --voice-dir takes/", ""]
    return "\n".join(lines)
