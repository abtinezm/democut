"""Human-sounding voices: Kyutai Pocket TTS, and Kyutai TTS 1.6B on a Mac.

Both run on this machine, in their own environment (``venvs.py``). Neither
calls a service: the weights are downloaded once by ``democut voices install``
and rendering is offline.

Only voices whose licence was read are offered. The model's authors also
publish two families under non-commercial terms (Expresso and EARS, i.e. the
predefined ``cosette`` and ``jean``); a promotional video cannot use them, so
they are refused by name rather than left for the user to discover.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, List, Optional

from democut import ffmpeg, venvs
from democut import platform_support as plat
from democut.voice import SAMPLE_RATE, VoiceEngine, VoiceUnavailable

CC0 = "CC0"
CC_BY = "CC BY 4.0"


def _voice(name, locale, licence, origin, path=None):
    return {"name": name, "locale": locale, "licence": licence, "origin": origin,
            "path": path or name}


# Checked against the README of huggingface.co/kyutai/tts-voices.
CATALOGUE = {
    "pocket": [
        _voice("javert", "fr_FR", CC0, "Unmute voice donation"),
        _voice("marius", "fr_FR", CC0, "Unmute voice donation"),
        _voice("estelle", "fr_FR", CC0, "Kyutai recording for unmute.sh"),
        _voice("bill_boerst", "en_US", CC0, "Voice Zero"),
        _voice("caro_davy", "en_US", CC0, "Voice Zero"),
        _voice("peter_yearsley", "en_GB", CC0, "Voice Zero"),
        _voice("stuart_bell", "en_US", CC0, "Voice Zero"),
        _voice("alba", "en_GB", CC_BY, "Alba MacKenna"),
    ],
    "kyutai-mlx": [
        _voice("developpeuse", "fr_FR", CC0, "Kyutai recording for unmute.sh",
               "unmute-prod-website/developpeuse-3.wav"),
        _voice("fabieng", "fr_FR", CC0, "Kyutai recording for unmute.sh",
               "unmute-prod-website/fabieng-enhanced-v2.wav"),
        _voice("cml-1406", "fr_FR", CC_BY, "CML-TTS",
               "cml-tts/fr/1406_1028_000009-0003_enhanced.wav"),
        _voice("cml-10087", "fr_FR", CC_BY, "CML-TTS",
               "cml-tts/fr/10087_11650_000028-0002_enhanced.wav"),
        _voice("cml-2154", "fr_FR", CC_BY, "CML-TTS",
               "cml-tts/fr/2154_2576_000020-0003_enhanced.wav"),
    ],
}  # type: Dict[str, List[Dict[str, str]]]

NON_COMMERCIAL = ("cosette", "jean")
# The model's licence asks for this line wherever the voice is published.
CREDITS = {
    "pocket": "Kyutai Pocket TTS, CC BY 4.0",
    "kyutai-mlx": "Kyutai TTS 1.6B, CC BY 4.0",
}
MODEL_LANGUAGES = {"fr": "french", "en": "english"}

# TikTok pace. Time-stretched, so the pitch does not move.
DEFAULT_SPEED = 1.08
MAX_PAUSE = 0.26
POLISH_VERSION = 6


def entry(engine: str, name: Optional[str]) -> Optional[Dict[str, str]]:
    for voice in CATALOGUE.get(engine, []):
        if voice["name"] == name:
            return voice
    return None


def polish_chain(speed: float, skip: float = 0.0) -> str:
    """Studio-dry model output, made to sit in a video.

    Silence first (the ends to almost nothing, pauses capped), then the pace,
    then a light tone: rumble out, a little chest and presence, and two early
    reflections some 30 dB down, enough not to sound like a voice in a void.
    ``skip`` drops a click a model puts at the very start of its output.
    """
    return (
        "atrim=start=%.3f,asetpts=PTS-STARTPTS,"
        "silenceremove=start_periods=1:start_silence=0.02:start_threshold=-45dB:"
        "stop_periods=-1:stop_duration=%.2f:stop_silence=%.2f:stop_threshold=-45dB,"
        "areverse,silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,"
        "areverse,atempo=%.3f,"
        "highpass=f=70,equalizer=f=180:t=q:w=1:g=1.5,equalizer=f=3500:t=q:w=1:g=2,"
        "aecho=1:1:13|29:0.035|0.02,aresample=%d"
        % (skip, MAX_PAUSE, MAX_PAUSE, speed, SAMPLE_RATE))


class NeuralEngine(VoiceEngine):
    """An engine that speaks a whole plan in one run of its worker."""

    default_speed = DEFAULT_SPEED
    skip = 0.0

    def __init__(self):
        self.speed = self.default_speed

    def available(self) -> bool:
        return venvs.python_for(self.name) is not None

    def why_unavailable(self) -> str:
        return venvs.why_missing(self.name)

    def list_voices(self, language: str) -> List[Dict[str, str]]:
        if not self.available():
            return []
        return [voice for voice in CATALOGUE[self.name]
                if voice["locale"].startswith(language[:2].lower())]

    def job(self, voice: str, language: str) -> Dict:
        raise NotImplementedError

    def synthesize(self, text, out_wav, voice, rate, work_dir):
        failed = self.synthesize_many(
            [{"id": "block", "text": text, "wav": out_wav, "voice": voice}], rate, work_dir)
        if failed:
            raise VoiceUnavailable(failed["block"])

    def synthesize_many(self, jobs, rate, work_dir, language="fr", script=None,
                        online=False):
        """Speak every block; ``rate`` has no meaning here, ``speed`` does."""
        if not jobs:
            return {}
        work_dir = Path(work_dir)
        raws = [work_dir / (Path(job["wav"]).stem + ".raw.wav") for job in jobs]
        request = self.job(jobs[0]["voice"], language)
        request["blocks"] = [{"text": job["text"], "wav": str(raw)}
                             for job, raw in zip(jobs, raws)]
        try:
            venvs.run_worker(self.name, request, work_dir, online=online)
        except venvs.VenvError as exc:
            return dict((job["id"], str(exc)) for job in jobs)
        failed = {}
        for job, raw in zip(jobs, raws):
            if not raw.is_file():
                failed[job["id"]] = "%s spoke nothing" % self.name
                continue
            ffmpeg.ffmpeg(["-i", str(raw), "-af", polish_chain(self.speed, self.skip),
                           "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(job["wav"])])
            raw.unlink()
        return failed


class PocketEngine(NeuralEngine):
    name = "pocket"

    def job(self, voice, language):
        return {"language": MODEL_LANGUAGES[language[:2].lower()], "voice": voice,
                "clone": is_sample(voice)}


class KyutaiEngine(NeuralEngine):
    name = "kyutai-mlx"
    skip = 0.03         # a -38 dB click, then 0.16 s of nothing, before every line

    def available(self) -> bool:
        return plat.current_os() == plat.MACOS and super(KyutaiEngine, self).available()

    def job(self, voice, language):
        known = entry(self.name, voice)
        return {"voice": known["path"] if known else voice, "quantize": 8}


# --------------------------------------------------------------------------
# Cloning: the user's own decision, never a default
# --------------------------------------------------------------------------

def is_sample(voice: Optional[str]) -> bool:
    """Whether this names an audio sample rather than a voice of the catalogue."""
    return bool(voice) and Path(voice).suffix.lower() in (
        ".wav", ".mp3", ".flac", ".m4a", ".safetensors")


def cloning_refusal(engine: str, voice: str) -> Optional[str]:
    """Why this sample cannot be cloned here, or None when it may be."""
    if engine != "pocket":
        return "cloning a voice from a sample is only wired for the pocket engine"
    if os.environ.get("DEMOCUT_VOICE_CLONING") != "1":
        return (
            "cloning a voice from a sample is off. To turn it on yourself: accept "
            "Kyutai's terms on huggingface.co/kyutai/pocket-tts, log in with "
            "`hf auth login`, then set DEMOCUT_VOICE_CLONING=1. Use your own voice, or "
            "one whose owner agreed to it")
    if not Path(voice).is_file():
        return "voice sample not found: %s" % voice
    return None


def warm_up(name: str, work_dir, language: str = "fr") -> List[str]:
    """Fetch the weights by speaking one word with each voice of a language."""
    from democut import voice as voice_module

    engine = voice_module.build_engine(name)
    ready = []
    for voice in CATALOGUE[name]:
        if not voice["locale"].startswith(language):
            continue
        failed = engine.synthesize_many(
            [{"id": "x", "text": "Bonjour." if language == "fr" else "Hello.",
              "wav": Path(work_dir) / ("%s.wav" % voice["name"]), "voice": voice["name"]}],
            180, work_dir, language=language, online=True)
        if failed:
            raise VoiceUnavailable("%s: %s" % (voice["name"], failed["x"]))
        ready.append(voice["name"])
    return ready
