"""Voice-over: interchangeable engines behind one interface.

Offline and free, unless ``elevenlabs`` is asked for by name. One block of text per scene, synthesised,
then *measured*: the measured duration drives both the scene lengths
and the caption timings, so the subtitles sit on the real audio instead of on
an estimate.

Engines
-------
``pocket`` Kyutai Pocket TTS, a human-sounding voice on the CPU, every OS. The
           default once installed (``democut voices install pocket``).
``kyutai-mlx``  Kyutai TTS 1.6B, Apple Silicon only, optional.
``recorded``    the user's own voice, cleaned and cut to the scenes.
``say``    macOS ``say``: explicit, personal, non-commercial use only.
``sapi``   Windows System.Speech: explicit, commercial rights not verified.
``files``  pre-recorded audio supplied by the user, one file per scene -- the
           only engine that works everywhere, and what CI uses.
``elevenlabs``  paid cloud voices, explicit only: sends the script to ElevenLabs.
``none``   silent render; captions fall back to a reading-speed estimate and QA
           reports ``needs_review``.

Two rules hold for every engine: the text is passed through a UTF-8 **file**,
never interpolated into a command line, and the language is never swapped
silently. If no voice exists for the requested language the engine reports it
and DemoCut goes silent rather than speaking French subtitles in English.
"""

from __future__ import annotations

import os
import re
import wave
from pathlib import Path
from typing import Dict, List, Optional

from democut import cache as cache_module
from democut import captions, ffmpeg, speech, venvs
from democut import platform_support as plat

SAMPLE_RATE = 48000

# How long a line lasts before anybody has said it: for a draft, the board, and the captions of
# a silent render. Measured on 76 lines: Javert says 3.2 words a second, the English voice 3.5;
# a little slower than both, as a line that lasts longer than planned moves everything after it.
SILENT_WORDS_PER_SECOND = 3.0

RIGHTS_WARNINGS = {
    "say": "personal, non-commercial use only",
    "sapi": "commercial rights not verified",
    "elevenlabs": "commercial use needs a paid ElevenLabs plan",
}

ENGINES = ("auto", "pocket", "kyutai-mlx", "recorded", "say", "sapi", "files",
           "elevenlabs", "none")
# One take or one file per scene: a scene id stands where a voice name would.
PER_SCENE = ("files", "recorded")

# Preferred fr_FR voices, best first, for the engines that have a catalogue.
PREFERRED = {
    "pocket": ["javert", "marius", "estelle"],
    "kyutai-mlx": ["developpeuse", "fabieng"],
    "elevenlabs": ["leo"],
    "say": ["Jacques", "Thomas", "Eddy (Français (France))", "Flo (Français (France))"],
    "sapi": ["Microsoft Hortense Desktop", "Microsoft Hortense", "Microsoft Julie"],
}


class VoiceUnavailable(RuntimeError):
    """This engine cannot speak this text right now."""


# --------------------------------------------------------------------------
# Engine interface
# --------------------------------------------------------------------------

class VoiceEngine(object):
    """Synthesise a block of text to a 48 kHz mono WAV."""

    name = "abstract"
    speed = 1.0             # tempo applied after synthesis, pitch untouched

    def available(self) -> bool:
        raise NotImplementedError

    def list_voices(self, language: str) -> List[Dict[str, str]]:
        """Installed voices whose locale starts with ``language``."""
        raise NotImplementedError

    def synthesize(self, text: str, out_wav: Path, voice: str, rate: int,
                   work_dir: Path) -> None:
        raise NotImplementedError

    def synthesize_many(self, jobs: List[Dict], rate: int, work_dir: Path,
                        language: str = "fr", script: Optional[List[Dict]] = None
                        ) -> Dict[str, str]:
        """Speak every ``{"id", "text", "wav", "voice"}``; say which ones failed.

        One at a time here. An engine that has to load a model overrides this
        and loads it once. ``script`` is every line of the video, for the engine
        that finds the asked ones inside a longer recording.
        """
        failed = {}
        for job in jobs:
            try:
                self.synthesize(job["text"], Path(job["wav"]), job["voice"], rate, work_dir)
                if self.speed != 1.0:
                    _change_speed(Path(job["wav"]), self.speed)
            except (VoiceUnavailable, ffmpeg.FFmpegError) as exc:
                failed[job["id"]] = str(exc)
        return failed

    def why_unavailable(self) -> str:
        return "engine %s is not available on this machine" % self.name


def _change_speed(wav: Path, speed: float) -> None:
    faster = wav.with_name(wav.stem + ".tempo.wav")
    ffmpeg.ffmpeg(["-i", str(wav), "-af", "atempo=%.3f" % speed, "-c:a", "pcm_s16le",
                   str(faster)])
    os.replace(str(faster), str(wav))


def _normalise_to_wav(source: Path, out_wav: Path) -> None:
    """Trim the silence an engine leaves, then force 48 kHz mono PCM.

    Trimming matters: ``say`` and SAPI both pad the start and the end, and that
    padding would otherwise drift every caption after it.
    """
    chain = (
        "silenceremove=start_periods=1:start_silence=0.03:start_threshold=-50dB,"
        "areverse,"
        "silenceremove=start_periods=1:start_silence=0.10:start_threshold=-50dB,"
        "areverse,"
        "aresample=%d" % SAMPLE_RATE
    )
    ffmpeg.ffmpeg(
        ["-i", str(source), "-af", chain, "-ac", "1", "-ar", str(SAMPLE_RATE),
         "-c:a", "pcm_s16le", str(out_wav)]
    )


def wav_duration(path) -> float:
    """Duration of a PCM WAV read from its header -- no subprocess needed."""
    with wave.open(str(path), "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate()
    return frames / float(rate) if rate else 0.0


# --------------------------------------------------------------------------
# macOS: say
# --------------------------------------------------------------------------

class SayEngine(VoiceEngine):
    name = "say"

    def __init__(self):
        self._bin = plat.find_binary("say", "DEMOCUT_SAY")

    def available(self) -> bool:
        return bool(self._bin)

    def list_voices(self, language: str) -> List[Dict[str, str]]:
        if not self._bin:
            return []
        code, stdout, _ = ffmpeg.run([self._bin, "-v", "?"], check=False, timeout=120)
        if code != 0:
            return []
        voices = []
        for line in stdout.splitlines():
            # "Jacques             fr_FR    # Bonjour..." and also
            # "Eddy (Français (France)) fr_FR    # ..." (a single space).
            match = re.match(r"^(.*?)\s+([a-z]{2}[_-][A-Z]{2})\s+#", line)
            if not match:
                continue
            name, locale = match.group(1).strip(), match.group(2)
            if locale.lower().startswith(language.lower()):
                voices.append({"name": name, "locale": locale})
        return voices

    def synthesize(self, text, out_wav, voice, rate, work_dir):
        if not self._bin:
            raise VoiceUnavailable("macOS `say` not found")
        stem = Path(out_wav).stem
        text_path = Path(work_dir) / (stem + ".txt")
        aiff_path = Path(work_dir) / (stem + ".aiff")
        plat.write_text(text_path, text)
        # -f passes the text as a file: nothing in it can be read as an option.
        code, _, stderr = ffmpeg.run(
            [self._bin, "-v", voice, "-r", str(int(rate)),
             "-f", str(text_path), "-o", str(aiff_path)],
            check=False,
            timeout=600,
        )
        if code != 0 or not aiff_path.is_file():
            raise VoiceUnavailable(
                "`say` failed for voice %r: %s" % (voice, stderr.strip()[:200])
            )
        _normalise_to_wav(aiff_path, Path(out_wav))
        aiff_path.unlink()


# --------------------------------------------------------------------------
# Windows: System.Speech through PowerShell
# --------------------------------------------------------------------------

# Written to the work directory and invoked with -File. Every input arrives as
# a parameter or through a UTF-8 file; nothing is interpolated into a command.
SAPI_SCRIPT = r"""param(
  [string]$Mode = "speak",
  [string]$TextPath = "",
  [string]$OutPath = "",
  [string]$VoiceName = "",
  [int]$Rate = 0
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
if ($Mode -eq "list") {
  foreach ($v in $synth.GetInstalledVoices()) {
    if ($v.Enabled) {
      $i = $v.VoiceInfo
      [Console]::Out.WriteLine("$($i.Name)`t$($i.Culture.Name)`t$($i.Gender)")
    }
  }
  $synth.Dispose()
  exit 0
}
if ($VoiceName -ne "") { $synth.SelectVoice($VoiceName) }
$synth.Rate = $Rate
$text = [System.IO.File]::ReadAllText($TextPath, [System.Text.Encoding]::UTF8)
$synth.SetOutputToWaveFile($OutPath)
$synth.Speak($text)
$synth.SetOutputToNull()
$synth.Dispose()
exit 0
"""


def words_per_minute_to_sapi_rate(wpm: int) -> int:
    """Map DemoCut's words-per-minute to SAPI's -10..10 scale.

    SAPI has no absolute rate. 180 wpm is roughly the neutral setting and each
    step is worth about 20 wpm, which keeps a plan portable between engines
    without pretending the two scales are identical.
    """
    return max(-10, min(10, int(round((wpm - 180) / 20.0))))


class SapiEngine(VoiceEngine):
    name = "sapi"

    def __init__(self):
        self._bin = plat.find_binary("powershell", "DEMOCUT_POWERSHELL") or \
            plat.find_binary("pwsh")

    def available(self) -> bool:
        return bool(self._bin) and plat.is_windows()

    def why_unavailable(self) -> str:
        if not plat.is_windows():
            return "SAPI is Windows-only"
        return "PowerShell not found on PATH"

    def _script(self, work_dir: Path) -> Path:
        path = Path(work_dir) / "democut-sapi.ps1"
        if not path.is_file():
            # BOM so Windows PowerShell 5.1 reads the file as UTF-8.
            plat.write_text(path, SAPI_SCRIPT, newline="\r\n", bom=True)
        return path

    def _invoke(self, work_dir: Path, args: List[str], timeout: int = 600):
        script = self._script(Path(work_dir))
        return ffmpeg.run(
            [self._bin, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(script)] + args,
            check=False,
            timeout=timeout,
        )

    def list_voices(self, language: str) -> List[Dict[str, str]]:
        if not self.available():
            return []
        import tempfile

        with tempfile.TemporaryDirectory(prefix="democut-voices-") as tmp:
            code, stdout, _ = self._invoke(Path(tmp), ["-Mode", "list"], timeout=180)
        if code != 0:
            return []
        voices = []
        for line in stdout.splitlines():
            parts = line.rstrip().split("\t")
            if len(parts) < 2:
                continue
            name, locale = parts[0].strip(), parts[1].strip()
            if locale.lower().startswith(language.lower()):
                voices.append({"name": name, "locale": locale})
        return voices

    def synthesize(self, text, out_wav, voice, rate, work_dir):
        if not self.available():
            raise VoiceUnavailable(self.why_unavailable())
        work_dir = Path(work_dir)
        stem = Path(out_wav).stem
        text_path = work_dir / (stem + ".txt")
        raw_path = work_dir / (stem + ".sapi.wav")
        plat.write_text(text_path, text)
        code, _, stderr = self._invoke(
            work_dir,
            ["-Mode", "speak", "-TextPath", str(text_path), "-OutPath", str(raw_path),
             "-VoiceName", voice, "-Rate", str(words_per_minute_to_sapi_rate(rate))],
        )
        if code != 0 or not raw_path.is_file():
            raise VoiceUnavailable(
                "SAPI failed for voice %r: %s" % (voice, stderr.strip()[:200])
            )
        _normalise_to_wav(raw_path, Path(out_wav))
        raw_path.unlink()


# --------------------------------------------------------------------------
# Any OS: audio files supplied by the user
# --------------------------------------------------------------------------

AUDIO_SUFFIXES = (".wav", ".mp3", ".m4a", ".aiff", ".aif", ".flac", ".ogg", ".opus")


class FilesEngine(VoiceEngine):
    """Pre-recorded narration: ``<dir>/<scene-id>.<ext>``, one file per scene.

    This is the portable engine: a real human voice, or a CI fixture, with no
    TTS installed anywhere. ``voice`` is the scene id, not a voice name.
    """

    name = "files"

    def __init__(self, directory):
        self.directory = Path(directory) if directory else None

    def available(self) -> bool:
        return bool(self.directory and self.directory.is_dir())

    def why_unavailable(self) -> str:
        if not self.directory:
            return "no voice directory given (--voice-dir)"
        return "voice directory %s not found" % self.directory

    def list_voices(self, language: str) -> List[Dict[str, str]]:
        if not self.available():
            return []
        return [
            {"name": path.stem, "locale": language}
            for path in sorted(self.directory.iterdir())
            if path.suffix.lower() in AUDIO_SUFFIXES
        ]

    def find(self, scene_id: str) -> Optional[Path]:
        if not self.available():
            return None
        for suffix in AUDIO_SUFFIXES:
            candidate = self.directory / (scene_id + suffix)
            if candidate.is_file():
                return candidate
        return None

    def synthesize(self, text, out_wav, voice, rate, work_dir):
        source = self.find(voice)
        if not source:
            raise VoiceUnavailable(
                "no audio file for scene %r in %s" % (voice, self.directory)
            )
        _normalise_to_wav(source, Path(out_wav))


class NullEngine(VoiceEngine):
    name = "none"

    def __init__(self, reason="voice disabled"):
        self.reason = reason

    def available(self) -> bool:
        return False

    def why_unavailable(self) -> str:
        return self.reason

    def list_voices(self, language: str) -> List[Dict[str, str]]:
        return []

    def synthesize(self, text, out_wav, voice, rate, work_dir):
        raise VoiceUnavailable("voice disabled")


# --------------------------------------------------------------------------
# Engine selection
# --------------------------------------------------------------------------

def build_engine(name: str = "auto", voice_dir=None, voice_file=None,
                 language: str = "fr") -> VoiceEngine:
    """Instantiate an engine by name; ``auto`` picks the best one present.

    A recording wins over everything, then Pocket TTS where it is installed and
    speaks the language, otherwise silence. System voices require explicit selection.
    """
    from democut import elevenlabs, neural, recorded

    name = (os.environ.get("DEMOCUT_VOICE_ENGINE") or name or "auto").lower()
    if name not in ENGINES:
        raise ValueError("unknown voice engine %r (%s)" % (name, ", ".join(ENGINES)))
    if name == "recorded" or (name == "auto" and voice_file):
        return recorded.RecordedEngine(voice_file, voice_dir)
    if name == "files" or (name == "auto" and voice_dir):
        return FilesEngine(voice_dir)
    if name == "none":
        return NullEngine()
    if name == "auto":
        pocket = neural.PocketEngine()
        return pocket if pocket.list_voices(language) else NullEngine(
            "Pocket TTS unavailable for %s; rendering silent: needs_review -- "
            "python -m democut voices install pocket" % language)
    return {"say": SayEngine, "sapi": SapiEngine, "pocket": neural.PocketEngine,
            "kyutai-mlx": neural.KyutaiEngine,
            "elevenlabs": elevenlabs.ElevenLabsEngine}[name]()


def available_engines(voice_dir=None) -> List[Dict[str, object]]:
    """Every engine with its availability, for ``doctor``."""
    from democut import elevenlabs, neural, recorded

    engines = [neural.PocketEngine(), neural.KyutaiEngine(), SayEngine(), SapiEngine(),
               recorded.RecordedEngine(None, voice_dir), FilesEngine(voice_dir),
               elevenlabs.ElevenLabsEngine()]
    report = []
    for engine in engines:
        usable = engine.available()
        report.append(
            {
                "engine": engine.name,
                "rights_warning": RIGHTS_WARNINGS.get(engine.name),
                "available": usable,
                "reason": None if usable else engine.why_unavailable(),
            }
        )
    return report


def estimate_duration(text: str) -> float:
    """Fallback length for a block when no engine can speak it."""
    words = max(1, len(text.split()))
    return max(1.0, words / SILENT_WORDS_PER_SECOND)


class VoiceSelection(object):
    """Which engine and voice were actually used, and why."""

    def __init__(self, engine: VoiceEngine, voice: Optional[str], requested: str,
                 language: str, note: Optional[str] = None):
        self.engine = engine
        self.voice = voice
        self.requested = requested
        self.language = language
        self.note = note

    @property
    def credit(self) -> Optional[str]:
        """The line this voice's licence asks for wherever the video goes."""
        from democut import neural

        model = neural.CREDITS.get(self.engine.name)
        if not model or not self.voice:
            return None
        voice = neural.entry(self.engine.name, self.voice)
        if voice and voice["licence"] != neural.CC0:
            return "%s (voix %s, %s)" % (model, voice["origin"], voice["licence"])
        return model

    def to_dict(self) -> Dict[str, object]:
        from democut import neural

        voice = neural.entry(self.engine.name, self.voice) or {}
        return {
            "engine": self.engine.name,
            "voice": self.voice,
            "speed": self.engine.speed,
            "credit": self.credit,
            "rights_warning": RIGHTS_WARNINGS.get(self.engine.name),
            "voice_licence": voice.get("licence"),
            "voice_origin": voice.get("origin"),
            "requested": self.requested,
            "language": self.language,
            "note": self.note,
        }


def select_voice(engine: VoiceEngine, requested: str, language: str,
                 asked: bool = True) -> VoiceSelection:
    """Resolve the voice to use, never swapping the language silently.

    ``asked`` is False when nobody chose ``requested``: another voice is then no news.
    """
    from democut import elevenlabs, neural

    if not engine.available():
        return VoiceSelection(engine, None, requested, language,
                              engine.why_unavailable())
    if engine.name in PER_SCENE:
        # Scene ids are the "voices"; nothing to resolve up front.
        return VoiceSelection(engine, None, requested, language, None)

    if engine.name in neural.CREDITS:
        if requested in neural.NON_COMMERCIAL:
            raise VoiceUnavailable("voice %r is published for non-commercial use only; pick "
                                   "one of `python -m democut voices list`" % requested)
        if neural.is_sample(requested):
            refusal = neural.cloning_refusal(engine.name, requested)
            if refusal:
                raise VoiceUnavailable(refusal)
            if language[:2].lower() not in neural.MODEL_LANGUAGES:
                raise VoiceUnavailable("%s does not speak %r" % (engine.name, language))
            return VoiceSelection(engine, requested, requested, language,
                                  "voice cloned from a sample the user supplied")

    if engine.name == "elevenlabs" and elevenlabs.VOICE_ID.match(requested or ""):
        return VoiceSelection(engine, requested, requested, language, None)

    installed = engine.list_voices(language)
    names = [voice["name"] for voice in installed]
    if not installed:
        return VoiceSelection(
            engine, None, requested, language,
            "no %s voice installed for engine %s -- rendering silent rather "
            "than switching language" % (language, engine.name),
        )
    if requested in names:
        return VoiceSelection(engine, requested, requested, language, None)
    for candidate in PREFERRED.get(engine.name, []):
        if candidate in names:
            return VoiceSelection(
                engine, candidate, requested, language,
                "voice %r not installed, used %r" % (requested, candidate) if asked else None,
            )
    chosen = installed[0]["name"]
    return VoiceSelection(
        engine, chosen, requested, language,
        "voice %r not installed, used %r" % (requested, chosen) if asked else None,
    )


# --------------------------------------------------------------------------
# Whole-plan synthesis
# --------------------------------------------------------------------------

class VoiceTrack(object):
    """The synthesised voice-over for a whole plan."""

    def __init__(self, selection: VoiceSelection):
        self.selection = selection
        self.available = selection.voice is not None or selection.engine.name in PER_SCENE
        self.blocks = []  # type: List[Dict]
        self.warnings = []  # type: List[str]
        if selection.note:
            self.warnings.append(selection.note)
        warning = RIGHTS_WARNINGS.get(selection.engine.name)
        if warning:
            self.warnings.append(warning)

    def by_scene(self, scene_id: str) -> Optional[Dict]:
        for block in self.blocks:
            if block["scene"] == scene_id:
                return block
        return None

    @property
    def spoken_blocks(self) -> int:
        return sum(1 for block in self.blocks if block["wav"])

    def word_timings(self) -> str:
        """How the caption times were obtained, for the report."""
        spoken = [block for block in self.blocks if block["wav"]]
        timed = [block for block in spoken if block.get("words")]
        if spoken and len(timed) == len(spoken):
            return "measured on the audio with faster-whisper (%s)" % speech.model_name()
        estimate = ("estimated proportionally from the measured block duration; "
                    "no forced alignment")
        if not timed:
            return estimate
        return "measured with faster-whisper for %s; the others are %s" % (
            ", ".join(block["scene"] for block in timed), estimate)

    def to_dict(self) -> Dict:
        return {
            "available": self.available,
            "selection": self.selection.to_dict(),
            "spoken_blocks": self.spoken_blocks,
            "total_blocks": len(self.blocks),
            "warnings": self.warnings,
            "blocks": [
                {
                    "scene": block["scene"],
                    "duration": round(block["duration"], 3),
                    "wav": Path(block["wav"]).name if block["wav"] else None,
                    "words_heard": block.get("heard"),
                }
                for block in self.blocks
            ],
        }


def _voice_cache_key(plan, scene, engine: VoiceEngine, target_voice: str) -> str:
    from democut import elevenlabs, neural, recorded

    payload = {
        "text": scene.voice,
        "voice": target_voice,
        "rate": plan.voice_rate,
        "engine": engine.name,
        "language": plan.language,
    }
    if engine.speed != 1.0:
        payload["speed"] = engine.speed
    if engine.name in neural.CREDITS:
        payload["polish"] = neural.POLISH_VERSION
        if neural.is_sample(target_voice):
            stat = Path(target_voice).stat()
            payload["sample_stat"] = [stat.st_size, int(stat.st_mtime_ns)]
    if engine.name == "elevenlabs":
        payload["model"] = elevenlabs.model()
    if isinstance(engine, FilesEngine):
        source = engine.find(scene.id)
        if source:
            stat = Path(source).stat()
            payload["source_stat"] = [stat.st_size, int(stat.st_mtime_ns)]
    if isinstance(engine, recorded.RecordedEngine):
        payload["clean"] = recorded.CLEAN_VERSION
        if engine.file:  # where a line lies depends on the lines around it
            payload["script"] = [other.voice for other in plan.scenes if other.voice]
    return cache_module.content_key(payload)


def synthesize_plan(plan, work_dir, engine_name: str = "auto", voice_dir=None,
                    cache=None) -> VoiceTrack:
    """Synthesise and measure every voice block of a plan.

    Falls back, loudly, to a silent render with estimated caption timings when
    no engine can speak. QA then reports ``needs_review`` rather than claiming
    a complete export. ``cache``, when given, reuses a previous render's WAV
    for a scene whose text, voice and engine have not changed.
    """
    engine = build_engine(plan.voice_engine if engine_name == "auto" else engine_name,
                          voice_dir or plan.voice_dir, plan.voice_file, plan.language)
    if plan.voice_speed:
        engine.speed = float(plan.voice_speed)
    from democut.plan import DEFAULT_VOICE

    selection = select_voice(engine, plan.voice_name, plan.language,
                             plan.explicit.get("voice_name") or plan.voice_name != DEFAULT_VOICE)
    if engine.name in ("recorded", "elevenlabs") and not engine.available():
        # Asked for by name: a silent video is not what the user meant.
        raise VoiceUnavailable(engine.why_unavailable())
    track = VoiceTrack(selection)

    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    script = [{"id": scene.id, "text": scene.voice,
               "wav": work_dir / ("voice-%02d-%s.wav" % (scene.index, scene.id)),
               "voice": scene.id if engine.name in PER_SCENE else selection.voice}
              for scene in plan.scenes if scene.voice]
    scenes = dict((scene.id, scene) for scene in plan.scenes)
    durations = {}  # type: Dict[str, float]
    if track.available:
        keys = {}
        for job in script:
            if not cache:
                continue
            keys[job["id"]] = _voice_cache_key(plan, scenes[job["id"]], engine, job["voice"])
            if cache.fetch("voice", job["id"], keys[job["id"]], ".wav", job["wav"]):
                duration = wav_duration(job["wav"])
                if duration > 0.05:
                    durations[job["id"]] = duration
        todo = [job for job in script if job["id"] not in durations]
        failed = engine.synthesize_many(todo, plan.voice_rate, work_dir,
                                        language=plan.language, script=script) if todo else {}
        for job in todo:
            problem = failed.get(job["id"])
            if not problem:
                duration = wav_duration(job["wav"])
                if duration > 0.05:
                    durations[job["id"]] = duration
                    if cache:
                        cache.store("voice", job["id"], keys[job["id"]], ".wav", job["wav"])
                    continue
                problem = "engine produced no audible audio"
            track.warnings.append("scene %s: %s" % (job["id"], problem))

    for job in script:
        spoken = job["id"] in durations
        if not spoken and Path(job["wav"]).is_file():
            Path(job["wav"]).unlink()
        duration = durations[job["id"]] if spoken else estimate_duration(job["text"])
        track.blocks.append({"scene": job["id"], "text": job["text"], "duration": duration,
                             "wav": str(job["wav"]) if spoken else None})
        scenes[job["id"]].voice_duration = duration

    if track.available and track.spoken_blocks == 0:
        track.available = False
        track.warnings.append(
            "no block could be spoken: rendering silent, captions timed by "
            "reading-speed estimate"
        )
    _time_words(track, plan.language, work_dir, cache)
    return track


def _time_words(track: VoiceTrack, language: str, work_dir: Path, cache) -> None:
    """Ask whisper, when it is installed, when each word is really said."""
    spoken = [block for block in track.blocks if block["wav"]]
    if not spoken or not speech.available():
        return
    try:
        heard = speech.transcribe([block["wav"] for block in spoken], language,
                                  work_dir, cache)
    except venvs.VenvError as exc:
        track.warnings.append("word timings are estimated: %s" % exc)
        return
    for block, words in zip(spoken, heard):
        timed, share = speech.align(captions.pop_tokens(block["text"]), words,
                                    block["duration"], language)
        block["heard"] = round(share, 3)
        # Too little in common to place anything: say so, keep the estimate.
        if share >= speech.HEARD_ENOUGH:
            block["words"] = timed
        else:
            track.warnings.append("scene %s: only %d %% of the words were recognised, its "
                                  "captions are timed by estimate"
                                  % (block["scene"], round(share * 100)))
