#!/usr/bin/env python3
"""The ten looks in both engines, side by side: the motion engine, then the FFmpeg one.

    python3 tools/make_engines_sheet.py exports/phase27/cli exports/phase27/ffmpeg/cli OUT.png [look ...]

Each folder holds one rendered video per look. Shows the opening, the proof and the
end card, 360 pixels wide each: about what a phone shows.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from make_looks_sheet import GAP, HIGH, LABEL, WIDE, row  # noqa: E402

from democut import ffmpeg, looks  # noqa: E402


def main() -> int:
    motion, flat, target = (Path(part).resolve() for part in sys.argv[1:4])
    slugs = sys.argv[4:] or [slug for slug in looks.available() if slug != looks.HOUSE]
    rows = []
    with tempfile.TemporaryDirectory(prefix="democut-engines-") as scratch:
        work = Path(scratch).resolve()
        for slug in slugs:
            name = looks.load(slug)["name"]
            for engine, folder in (("motion", motion), ("ffmpeg", flat)):
                rows.append(row(folder / slug, work / ("%s-%s.png" % (slug, engine)),
                                "%s   --engine %s" % (name, engine)))
        spots = "|".join("%d_%d" % (at % 4 * (3 * WIDE + 2 * GAP), at // 4 * (HIGH + LABEL + GAP))
                         for at in range(len(rows)))
        target.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg.ffmpeg(["-y"] + [part for item in rows for part in ("-i", item.name)] + [
            "-filter_complex", "xstack=inputs=%d:layout=%s:fill=white" % (len(rows), spots),
            "-frames:v", "1", str(target)], cwd=work)
    print(target)
    return 0


if __name__ == "__main__":
    sys.exit(main())
