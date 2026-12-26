"""Regenerate the synthetic artifact image for the claude-skill example.

    python tools/make_demo_skill_artifact.py
    (Windows: py tools\\make_demo_skill_artifact.py)

BRIEF.md's subject type 2 is a Claude Code skill: usually nothing visual, so
DemoCut renders a clean terminal scene (prompt -> steps -> result) plus the
artifact the skill produced (file, image, report). This script draws that
artifact -- a one-page preview of a changelog file a fictional "/changelog"
skill would have written -- with FFmpeg filters, so nothing is invented
about a real product: it is an illustrative, clearly labelled example.

Output (git-ignored, reproducible from this one command):
    rushes/skill-artifact.png
"""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from democut import assets, ffmpeg  # noqa: E402
from democut.render import TextPool, drawbox, drawtext, hex_to_ffmpeg  # noqa: E402

WIDTH, HEIGHT = 900, 1360
BODY_SIZE = 56
BODY_COLUMNS = 22
BODY_LEADING = 64
PAGE = "#FFFFFF"
BORDER = "#D8DDE3"
INK = "#12161C"
MUTED = "#5B6472"
ACCENT = "#2457C5"

OUTPUT = REPO_ROOT / "rushes" / "skill-artifact.png"

LINES = [
    ("heading", "CHANGELOG.md"),
    ("muted", "généré par l'exemple de skill /changelog -- fichier fictif"),
    ("gap", ""),
    ("section", "## 1.4.0"),
    ("bullet", "- Ajoute le cache de rendu par scène"),
    ("bullet", "- Ajoute les presets terminal et light"),
    ("bullet", "- Corrige l'ordre des masques de confidentialité"),
    ("gap", ""),
    ("section", "## 1.3.0"),
    ("bullet", "- Première publication du moteur de rendu"),
    ("bullet", "- Ajoute la synthèse vocale hors ligne"),
]


def body_rows():
    """Wrap the original file lines for display without changing their text."""
    return [row for kind, text in LINES if kind == "bullet"
            for row in textwrap.wrap(text, width=BODY_COLUMNS)]


def content_bottom():
    return (44 + 80 + 110 + 2 * 64 + 2 * 20
            + len(body_rows()) * BODY_LEADING)


def main() -> int:
    work = REPO_ROOT / ".make_demo_skill_artifact_work"
    work.mkdir(exist_ok=True)
    try:
        _render(work)
    finally:
        import shutil

        shutil.rmtree(str(work), ignore_errors=True)
    print("artifact -> %s" % OUTPUT)
    return 0


def _render(work: Path) -> None:
    pool = TextPool(work)
    fonts_rel = assets.stage_fonts(work)
    sans = fonts_rel + "/" + assets.FONT_ROLES["sans"]
    sans_bold = fonts_rel + "/" + assets.FONT_ROLES["sans_bold"]
    mono = fonts_rel + "/" + assets.FONT_ROLES["mono"]

    chain = [
        drawbox(0, 0, WIDTH, HEIGHT, hex_to_ffmpeg(PAGE)),
        drawbox(0, 0, WIDTH, HEIGHT, hex_to_ffmpeg(BORDER), 2),
        drawbox(48, 44, 6, 64, hex_to_ffmpeg(ACCENT)),
    ]
    y = 44
    for kind, text in LINES:
        if kind == "heading":
            chain.append(drawtext(pool, text, mono, 60, hex_to_ffmpeg(INK), "72", str(y)))
            y += 80
        elif kind == "muted":
            for row in textwrap.wrap(text, width=38):
                chain.append(drawtext(pool, row, sans, 36, hex_to_ffmpeg(MUTED), "72", str(y)))
                y += 44
            y += 22
        elif kind == "section":
            chain.append(drawtext(pool, text, sans_bold, 48, hex_to_ffmpeg(ACCENT), "72", str(y)))
            y += 64
        elif kind == "bullet":
            for row in textwrap.wrap(text, width=BODY_COLUMNS):
                chain.append(drawtext(pool, row, mono, BODY_SIZE, hex_to_ffmpeg(INK), "72", str(y)))
                y += BODY_LEADING
        else:
            y += 20

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.ffmpeg(
        [
            "-f", "lavfi", "-i", "color=c=%s:s=%dx%d:d=1" % (hex_to_ffmpeg(PAGE), WIDTH, HEIGHT),
            "-vf", ",".join(chain),
            "-frames:v", "1", "-update", "1", "-q:v", "2",
            str(OUTPUT.resolve()),
        ],
        cwd=work,
    )


if __name__ == "__main__":
    sys.exit(main())
