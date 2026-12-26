#!/usr/bin/env python3
"""Cut the three clips of the Studio's first screen out of real renders.

    python3 tools/make_showcase.py [exports/phase23]

Three seconds each, silent, small enough to ship, each in another look. They are the
videos DemoCut makes of ``examples/``: render those first, in ``<exports>/<name>/<look>/``. What the pictures in them owe to
their authors is in ``democut/studio/show/credits.json``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import ffmpeg  # noqa: E402
from democut import platform_support as plat  # noqa: E402

SECONDS = 3.0
# Name, look, where the clip starts in the render, where its still is taken in the clip.
CLIPS = (("app-capture", "neon-arcade", 0.0, 1.2), ("cli", "riso-zine", 8.0, 0.9),
         ("claude-skill", "editorial-luxe", 7.0, 2.0))
CREDITS = [
    {"clip": "cli", "title": "Zenith Z-19 Terminal", "by": "ajmexico", "licence": "CC BY 2.0"},
    {"clip": "claude-skill", "title": "Typewriter Keys", "by": "hill.josh", "licence": "CC BY 2.0"},
]


def main() -> int:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "exports" / "phase23"
    target = ROOT / "democut" / "studio" / "show"
    target.mkdir(parents=True, exist_ok=True)
    for name, look, start, still in CLIPS:
        clip = target / (name + ".mp4")
        cut = ["-ss", str(start), "-t", str(SECONDS), "-i",
               str(source / name / look / "final.mp4"), "-an"]
        ffmpeg.ffmpeg(["-y"] + cut + [
            "-vf", "scale=540:960:flags=lanczos", "-c:v", "libx264", "-preset", "veryslow",
            "-crf", "27", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(clip)])
        ffmpeg.ffmpeg(["-y", "-ss", str(still), "-i", str(clip), "-frames:v", "1", "-q:v", "4",
                       str(clip.with_suffix(".jpg"))])
        print("%s: %d KB" % (clip.name, clip.stat().st_size // 1024))
    plat.write_text(target / "credits.json", json.dumps(CREDITS, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
