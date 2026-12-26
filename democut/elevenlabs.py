"""ElevenLabs: the one voice engine that leaves this machine, and only on request.

``auto`` never picks it. Each line of narration is sent to api.elevenlabs.io
and billed to the user's own account, one credit per character on the default
model. A line already in the render cache is not sent again.

The API key comes from ``ELEVENLABS_API_KEY`` or, on a Mac, from the Keychain
item ``democut-elevenlabs``. It is never written, logged or put in a report.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

from democut import ffmpeg, web_assets
from democut import platform_support as plat
from democut.voice import VoiceEngine, VoiceUnavailable, _change_speed, _normalise_to_wav

API = "https://api.elevenlabs.io/v1/text-to-speech/%s?output_format=mp3_44100_128"
KEY_ENV = "ELEVENLABS_API_KEY"
MODEL_ENV = "DEMOCUT_ELEVENLABS_MODEL"
KEYCHAIN_ITEM = "democut-elevenlabs"
DEFAULT_MODEL = "eleven_multilingual_v2"
TIMEOUT = 90
MAX_AUDIO = 30 << 20

# Library voices by short name. Any other voice works by its 20-character id.
VOICES = {
    "leo": {"id": "jsScnYkNNda9Q1NES5nn", "locales": ("fr_FR", "en_US"),
            "origin": "ElevenLabs voice library, Léo - Energetic & Engaging"},
}
VOICE_ID = re.compile(r"^[A-Za-z0-9]{20}$")


def voice_id(name: str) -> Optional[str]:
    if name in VOICES:
        return VOICES[name]["id"]
    return name if VOICE_ID.match(name or "") else None


def model() -> str:
    return os.environ.get(MODEL_ENV) or DEFAULT_MODEL


def api_key() -> Optional[str]:
    key = os.environ.get(KEY_ENV, "").strip()
    if key or plat.current_os() != "darwin":
        return key or None
    try:
        found = subprocess.run(
            ["security", "find-generic-password", "-s", KEYCHAIN_ITEM, "-w"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return found.stdout.decode("utf-8", "replace").strip() or None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The key belongs to ElevenLabs, never to wherever a redirect points."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(request, timeout):
    """The one place that touches the network. Tests replace it."""
    return urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout)


class AccountProblem(VoiceUnavailable):
    """The key, the plan or the credits: the next line would fail as well."""


def _explain(error: urllib.error.HTTPError) -> VoiceUnavailable:
    try:
        detail = json.loads(error.read(20000).decode("utf-8", "replace")).get("detail")
    except (ValueError, AttributeError, OSError):
        detail = None
    if isinstance(detail, dict):
        detail = detail.get("message") or detail.get("status")
    text = "ElevenLabs answered %d: %s" % (error.code, str(detail or error.reason)[:300])
    return (AccountProblem if error.code in (401, 402, 403) else VoiceUnavailable)(text)


class ElevenLabsEngine(VoiceEngine):
    name = "elevenlabs"

    def available(self) -> bool:
        return not web_assets.offline() and bool(api_key())

    def why_unavailable(self) -> str:
        if web_assets.offline():
            return "ElevenLabs needs the network: drop --offline or DEMOCUT_OFFLINE"
        return ("no ElevenLabs key: set %s, or on a Mac run "
                "`security add-generic-password -a democut -s %s -w`"
                % (KEY_ENV, KEYCHAIN_ITEM))

    def list_voices(self, language: str) -> List[Dict[str, str]]:
        return [{"name": name, "locale": locale, "origin": voice["origin"]}
                for name, voice in VOICES.items() for locale in voice["locales"]
                if locale.lower().startswith(language[:2].lower())]

    def synthesize(self, text, out_wav, voice, rate, work_dir):
        self._speak(api_key(), text, Path(out_wav), voice)

    def synthesize_many(self, jobs, rate, work_dir, language="fr", script=None):
        """One request per line, each told its neighbours so the tone carries over."""
        key = api_key()
        lines = script or jobs
        order = [line["id"] for line in lines]
        failed = {}  # type: Dict[str, str]
        blocked = None
        for job in jobs:
            if blocked:
                failed[job["id"]] = blocked
                continue
            at = order.index(job["id"])
            before = lines[at - 1]["text"] if at else None
            after = lines[at + 1]["text"] if at + 1 < len(lines) else None
            try:
                self._speak(key, job["text"], Path(job["wav"]), job["voice"], before, after)
                if self.speed != 1.0:
                    _change_speed(Path(job["wav"]), self.speed)
            except (VoiceUnavailable, ffmpeg.FFmpegError) as exc:
                failed[job["id"]] = str(exc)
                if isinstance(exc, AccountProblem):
                    blocked = str(exc)
        return failed

    def _speak(self, key, text, out_wav, voice, before=None, after=None):
        target = voice_id(voice)
        if not key:
            raise AccountProblem(self.why_unavailable())
        if not target:
            raise VoiceUnavailable("%r is neither a known voice nor an ElevenLabs id" % voice)
        body = {"text": text, "model_id": model()}
        if model() == DEFAULT_MODEL:
            if before:
                body["previous_text"] = before
            if after:
                body["next_text"] = after
        request = urllib.request.Request(
            API % target, data=json.dumps(body).encode("utf-8"), method="POST",
            headers={"xi-api-key": key, "Content-Type": "application/json",
                     "Accept": "audio/mpeg"})
        try:
            with _open(request, TIMEOUT) as response:
                audio = response.read(MAX_AUDIO + 1)
        except urllib.error.HTTPError as exc:
            raise _explain(exc)
        except (OSError, ValueError) as exc:
            raise VoiceUnavailable("ElevenLabs could not be reached: %s"
                                   % (getattr(exc, "reason", None) or type(exc).__name__))
        if not audio or len(audio) > MAX_AUDIO:
            raise VoiceUnavailable("ElevenLabs sent no usable audio")
        source = out_wav.with_name(out_wav.stem + ".eleven.mp3")
        source.write_bytes(audio)
        try:
            _normalise_to_wav(source, out_wav)
        finally:
            source.unlink()
