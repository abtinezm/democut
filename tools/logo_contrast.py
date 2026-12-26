#!/usr/bin/env python3
"""How well the line through DemoCut's C shows on every look's real end card.

    python3 tools/logo_contrast.py [out/logo] [look ...]

Each end card is rendered twice, with the line and with it left out: what
differs is the line, and what it covers is the ground it is read against,
textures, lights and halftones included. Prints the median contrast and the
share of the line that holds 3:1, and exits 1 when a card falls short.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import statistics
import sys
from pathlib import Path
from typing import Dict, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import ffmpeg, looks, theme  # noqa: E402
from tools.look_stills import still  # noqa: E402

LEAST = 3.0
SHARE = 0.9             # a dot of halftone or a light under the line may dip below
SOURCE = ROOT / "examples" / "cli"


def without_line(props: Dict) -> None:
    for line in props["scenes"][-1]["outro"]["lines"]:
        for run in line:
            if "cut" in run:
                run["cut"]["colour"] = "transparent"


def measure(out: Path, name: str, slug: str, values: Dict) -> Tuple[str, float, float]:
    shown, bare = out / (name + ".png"), out / (name + "-bare.png")
    still(SOURCE, shown, slug, values, "end", "DemoCut")
    still(SOURCE, bare, slug, values, "end", "DemoCut", without_line)
    one, width, _ = ffmpeg.read_rgb_frame(shown, 0)
    other, _, _ = ffmpeg.read_rgb_frame(bare, 0)
    ratios = []
    for at in range(0, len(one), 3):
        if one[at:at + 3] != other[at:at + 3]:
            # Its soft edges are half one colour, half the other: only its body counts.
            row = 3 * width
            around = (at - 9, at + 9, at - 3 * row, at + 3 * row)
            if all(0 <= near < len(one) and one[near:near + 3] != other[near:near + 3]
                   for near in around):
                ratios.append(theme.contrast("#" + one[at:at + 3].hex(),
                                             "#" + other[at:at + 3].hex()))
    if not ratios:
        return name, 1.0, 0.0
    return name, statistics.median(ratios), sum(r >= LEAST for r in ratios) / len(ratios)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path, nargs="?", default=ROOT / "out" / "logo")
    parser.add_argument("looks", nargs="*")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    wanted = [(slug + end, slug, values)
              for slug in (args.looks or [s for s in looks.available() if s != looks.HOUSE])
              for end, values in (("", {}), ("-variant", looks.load(slug)["variant"]["set"]))]
    short = 0
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for job in [pool.submit(measure, out, *each) for each in wanted]:
            name, median, share = job.result()
            held = median >= LEAST and share >= SHARE
            short += not held
            print("%-24s %5.2f:1  %3.0f%% of the line at 3:1  %s"
                  % (name, median, 100 * share, "ok" if held else "TOO FAINT"))
    return 1 if short else 0


if __name__ == "__main__":
    sys.exit(main())
