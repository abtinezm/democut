#!/usr/bin/env python3
"""Lays the pictures of a tour side by side, to be judged together: contact.py OUT PICTURE..."""

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from democut import ffmpeg      # noqa: E402


def sheet(target: Path, pictures, across: int = 2, wide: int = 1000) -> Path:
    given, filters = [], []
    for at, picture in enumerate(pictures):
        given += ["-i", str(picture)]
        filters.append("[%d]scale=%d:%d:force_original_aspect_ratio=decrease:flags=lanczos,"
                       "pad=%d:%d:0:0:0x808080[p%d]" % (at, wide, wide * 3 // 4, wide + 12, wide * 3 // 4 + 12, at))
    spots = "|".join("%d_%d" % (at % across * (wide + 12), at // across * (wide * 3 // 4 + 12))
                     for at in range(len(pictures)))
    graph = ";".join(filters) + ";" + "".join("[p%d]" % at for at in range(len(pictures)))
    graph += "xstack=inputs=%d:layout=%s:fill=0x808080" % (len(pictures), spots) if len(pictures) > 1 else "null"
    target.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.ffmpeg(given + ["-filter_complex", graph, "-frames:v", "1", "-y", str(target)])
    return target


if __name__ == "__main__":
    print(sheet(Path(sys.argv[1]), [Path(item) for item in sys.argv[2:]]))
