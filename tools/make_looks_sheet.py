#!/usr/bin/env python3
"""One picture of every look, out of the videos that were really rendered.

    python3 tools/make_looks_sheet.py [exports/phase27] [--example cli]... [--out ALL.png]

Reads ``<example>/<slug>/`` and ``<example>/<slug>-variant/`` under the folder, as
``tools/render_looks.py`` leaves them. Writes ``ALL.png`` there: opening, proof
and end of the ten looks, then the same with the knobs of each look's own variant
changed. With the default example alone, it also writes a lighter copy for the
README and the stills of the Studio's gallery.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import assets, ffmpeg, looks  # noqa: E402

WIDE, HIGH, GAP, LABEL = 360, 640, 12, 56
STILL = (270, 360)          # what the gallery shows, three quarters


def moments(folder: Path) -> List[float]:
    """The opening once it has landed, the proof on its result, the end card before it leaves."""
    report = json.loads((folder / "render-report.json").read_text(encoding="utf-8"))
    scenes = report["geometry"]
    ends = [scene["start_time"] + scene["duration"] for scene in scenes]
    proof = next(at for at, scene in enumerate(scenes) if at and scene["card"])
    return [min(ends[0] - 0.6, 1.3), ends[proof] - 1.0, report["total_duration"] - 0.8]


def row(folder: Path, target: Path, title: str) -> Path:
    """Three frames of one video, side by side, under its name."""
    given, chain = [], []
    for at, moment in enumerate(moments(folder)):
        given += ["-ss", "%.3f" % moment, "-i", str(folder / "final.mp4")]
        chain.append("[%d:v]trim=end_frame=1,scale=%d:%d:flags=lanczos,setsar=1[f%d]"
                     % (at, WIDE, HIGH, at))
    name = target.with_suffix(".txt")
    name.write_text(title, encoding="utf-8")
    font = target.parent / "face.ttf"
    font.write_bytes(assets.font_path("mono_bold").read_bytes())
    chain.append("[f0][f1][f2]hstack=3,pad=%d:%d:%d:%d:white,drawtext=textfile=%s:fontfile=%s:"
                 "expansion=none:fontsize=30:fontcolor=black:x=%d:y=14" % (
                     3 * WIDE + 2 * GAP, HIGH + LABEL + GAP, GAP, LABEL, name.name, font.name, GAP))
    ffmpeg.ffmpeg(["-y"] + given + ["-filter_complex", ";".join(chain), "-frames:v", "1",
                                    target.name], cwd=target.parent)
    return target


def gallery(videos: Path) -> None:
    """The covers, as the Studio shows them. A look with no video here keeps its still."""
    folder = ROOT / "democut" / "studio" / "looks"
    folder.mkdir(parents=True, exist_ok=True)
    for slug in looks.available():
        cover = videos / slug / "cover.png"
        if cover.is_file():
            ffmpeg.ffmpeg(["-y", "-i", str(cover), "-vf",
                           "scale=%d:-2:flags=lanczos,crop=%d:%d:0:(ih-oh)/2" % (STILL[0], *STILL),
                           "-q:v", "3", str(folder / (slug + ".jpg"))])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", nargs="?", type=Path, default=ROOT / "exports" / "phase27")
    parser.add_argument("--example", action="append", help="repeat for several; cli by default")
    parser.add_argument("--out", type=Path, help="the picture, ALL.png in the folder by default")
    options = parser.parse_args()
    source = options.source.resolve()
    target = (options.out or source / "ALL.png").resolve()
    examples = options.example or ["cli"]
    target.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    with tempfile.TemporaryDirectory(prefix="democut-looks-") as scratch:
        work = Path(scratch).resolve()
        for example in examples:
            for slug in looks.available():
                if slug == looks.HOUSE:
                    continue
                folder, look = source / example / slug, looks.load(slug)
                said = "" if len(examples) == 1 else "   " + example
                changed = " ".join("--set %s=%s" % pair for pair in look["variant"]["set"].items())
                rows.append(row(folder, work / ("%s-%s.png" % (example, slug)),
                                look["name"] + "   --look " + slug + said))
                rows.append(row(folder.with_name(slug + "-variant"),
                                work / ("%s-%s-variant.png" % (example, slug)), changed))
        spots = "|".join("%d_%d" % (at % 4 * (3 * WIDE + 2 * GAP), at // 4 * (HIGH + LABEL + GAP))
                         for at in range(len(rows)))
        ffmpeg.ffmpeg(["-y"] + [part for item in rows for part in ("-i", item.name)] + [
            "-filter_complex", "xstack=inputs=%d:layout=%s:fill=white" % (len(rows), spots),
            "-frames:v", "1", str(target)], cwd=work)
    if examples == ["cli"]:
        gallery(source / "cli")
        ffmpeg.ffmpeg(["-y", "-i", str(target), "-vf", "scale=1800:-2:flags=lanczos",
                       "-q:v", "4", str(ROOT / "docs" / "looks.jpg")])
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
