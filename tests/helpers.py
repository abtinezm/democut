"""Shared test helpers: real media fixtures built on the fly, plan builders."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# The suite must give the same answer on every machine: the optional speech
# packages are switched off here, and the tests that need one fake its answer.
for _name in ("DEMOCUT_POCKET_PYTHON", "DEMOCUT_KYUTAI_PYTHON", "DEMOCUT_WHISPER_PYTHON"):
    os.environ[_name] = ""

from democut import ffmpeg  # noqa: E402
from democut import platform_support as plat  # noqa: E402
from democut import voice as voice_module  # noqa: E402


def have_ffmpeg() -> bool:
    return ffmpeg.find_ffmpeg() is not None


# The plans DemoCut ships. The demo's recording is made on the owner's machine and its card
# beside it, neither committed: elsewhere, only the examples can be built.
SHIPPED = tuple(folder for folder in ("demo", "examples/app-capture", "examples/claude-skill", "examples/cli")
                if folder != "demo" or ((REPO_ROOT / "rushes" / "studio-session.mp4").is_file()
                                        and (REPO_ROOT / "demo" / "assets" / "mcp-session.png").is_file()))

requires_ffmpeg = unittest.skipUnless(have_ffmpeg(), "ffmpeg not available")


def have_tts() -> bool:
    engine = voice_module.build_engine("auto")
    if not engine.available():
        return False
    selection = voice_module.select_voice(engine, "Jacques", "fr")
    if not selection.voice:
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="democut-tts-test-") as tmp:
            target = Path(tmp) / "probe.wav"
            engine.synthesize("Bonjour, voici une démonstration.", target,
                              selection.voice, 180, Path(tmp))
            return voice_module.wav_duration(target) > 0.05
    except (voice_module.VoiceUnavailable, ffmpeg.FFmpegError, OSError):
        return False


requires_tts = unittest.skipUnless(have_tts(), "no working local speech engine (actual synthesis probe failed)")


class TempDirCase(unittest.TestCase):
    """A test case with a scratch directory, cleaned up afterwards."""

    def setUp(self):
        super().setUp()
        self._tmp = tempfile.TemporaryDirectory(prefix="democut-test-")
        self.tmp = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()
        super().tearDown()

    def path(self, name: str) -> str:
        return os.path.join(self.tmp, name)


class EnvironmentCase(TempDirCase):
    """Temp directory plus environment variables restored after each test."""

    def setUp(self):
        super().setUp()
        self._saved_env = dict(os.environ)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved_env)
        super().tearDown()

    def set_env(self, **values):
        for key, value in values.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def make_clip(
    path,
    width: int = 640,
    height: int = 360,
    duration: float = 3.0,
    fps: int = 30,
    audio: bool = True,
    rotation: int = 0,
) -> str:
    """Render a real test clip with FFmpeg: no binary fixtures in the repo."""
    path = str(path)
    args = [
        "-f", "lavfi",
        "-i", "testsrc2=size=%dx%d:rate=%d:duration=%.3f"
              % (width, height, fps, duration),
    ]
    if audio:
        args += ["-f", "lavfi", "-i", "sine=frequency=440:duration=%.3f" % duration]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
             "-r", str(fps)]
    if audio:
        args += ["-c:a", "aac", "-ar", "48000"]
    args += [path]
    ffmpeg.ffmpeg(args)
    if rotation:
        rotated = path + ".rot.mp4"
        ffmpeg.ffmpeg(["-display_rotation", str(rotation), "-i", path, "-c", "copy",
                       rotated])
        os.replace(rotated, path)
    return path


def make_image(path, width: int = 800, height: int = 600) -> str:
    ffmpeg.ffmpeg(
        ["-f", "lavfi",
         "-i", "testsrc2=size=%dx%d:rate=1:duration=1" % (width, height),
         "-frames:v", "1", "-update", "1", str(path)]
    )
    return str(path)


def make_voice_file(path, duration: float = 1.5) -> str:
    """A stand-in narration file for the ``files`` voice engine."""
    ffmpeg.ffmpeg(
        ["-f", "lavfi",
         "-i", "sine=frequency=330:duration=%.3f:sample_rate=48000" % duration,
         "-ac", "1", "-c:a", "pcm_s16le", str(path)]
    )
    return str(path)


def minimal_plan(source, **overrides) -> dict:
    """A plan that validates, so tests can break exactly one thing at a time."""
    plan = {
        "version": 1,
        "project": "test",
        "language": "fr",
        "preset": "studio",
        "voice": {"name": "Jacques", "rate": 180},
        "scenes": [
            {
                "id": "hook",
                "type": "title",
                "title": "Une promesse",
                "voice": "Voici la promesse.",
                "evidence": "framing, no factual claim",
            },
            {
                "id": "proof",
                "type": "capture",
                "source": str(source),
                "in": "00:00:00.000",
                "out": "00:00:02.000",
                "voice": "Et voici la preuve.",
                "evidence": "capture 00:00:00 - 00:00:02",
            },
            {
                "id": "cta",
                "type": "cta",
                "title": "À toi de jouer",
                "voice": "Un plan JSON, une commande, et la QA tranche.",
                "evidence": "framing, no factual claim",
            },
        ],
    }
    plan.update(overrides)
    return plan


def example_media() -> None:
    """Draw the media of the shipped examples when this copy does not have them yet.

    They are ignored by git, so a fresh download starts without any.
    """
    if not have_ffmpeg():
        return
    from tools import make_demo_app, make_demo_skill_artifact

    for name, tool in (("app-session.mp4", make_demo_app), ("skill-artifact.png", make_demo_skill_artifact)):
        if not (REPO_ROOT / "rushes" / name).is_file():
            with contextlib.redirect_stdout(io.StringIO()):
                tool.main()
