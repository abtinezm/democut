#!/usr/bin/env python3
"""Real frames of a plan in every look and its variant, without rendering a video.

    python3 tools/look_stills.py examples/cli out/stills [look ...]
        [--at hook|proof|end|SECONDS] [--project DemoCut]

Writes ``<look>.png`` and ``<look>-variant.png`` at full size and ``SHEET.png``,
360 pixels wide each: about what a phone shows. Prints what stands too close
and exits 1 if any layout is crowded, keeping the sheet for inspection.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import clearance, ffmpeg, looks, motion, node, render  # noqa: E402
from democut import platform_support as plat  # noqa: E402
from democut.plan import EditPlan  # noqa: E402

COLUMNS, WIDE, HIGH, GAP = 5, 360, 640, 10


def frame_at(props: Dict, moment: str) -> int:
    """The opening once everything on it has landed, the proof on its result, the end card."""
    scenes = props["scenes"]
    if moment == "hook":
        return (scenes[0].get("cutAt") or scenes[0]["durationInFrames"] - 12) - 3
    if moment not in ("proof", "end"):
        return int(round(float(moment) * props["output"]["fps"]))
    shared = [spec["durationInFrames"] for spec in props["transitions"]]
    ends = [sum(scene["durationInFrames"] for scene in scenes[:at + 1]) - sum(shared[:at])
            for at in range(len(scenes))]
    if moment == "end":
        return ends[-1] - 24
    proof = [at for at, scene in enumerate(scenes) if at and scene["type"] not in ("title", "cta")]
    return ends[(proof or [0])[0]] - 24


def still(source: Path, target: Path, slug: str, values: Dict, moment: str,
          project: str = "", tweak: Callable[[Dict], None] = lambda props: None
          ) -> Tuple[str, List]:
    plan = EditPlan.load(str(source / "edit-plan.json"))
    plan.style = dict(plan.style or {}, look=slug, **values)
    plan.project = project or plan.project
    scratch = Path(tempfile.mkdtemp(prefix="democut-still-")).resolve()
    work = scratch / "work"
    work.mkdir()
    try:
        built = motion.prepare(plan, render.preset_for(plan)[0], work, work / "public",
                               "none", None, allow_network=False).built
        props = dict(built.props, audio=None)
        tweak(props)
        plat.write_text(work / "props.json", json.dumps(props, ensure_ascii=False))
        command = ["still", node.COMPOSITION_ID, str(target),
                   "--props=" + str(work / "props.json"),
                   "--public-dir=" + str(work / "public"),
                   "--frame=%d" % frame_at(props, moment), "--log=error"]
        try:
            node.run_remotion(command)
        except node.NodeUnavailable:    # two of them wanted the same port
            node.run_remotion(command)
    finally:
        shutil.rmtree(str(scratch), ignore_errors=True)
    return target.stem, clearance.crowded(built.layout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("looks", nargs="*")
    parser.add_argument("--at", default="hook")
    parser.add_argument("--project", default="", help="sign the end card with this name")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    wanted = [(slug + end, slug, values)
              for slug in (args.looks or [s for s in looks.available() if s != looks.HOUSE])
              for end, values in (("", {}), ("-variant", looks.load(slug)["variant"]["set"]))]
    crowded = False
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        waiting = [pool.submit(still, args.source, out / (name + ".png"), slug, values, args.at,
                               args.project)
                   for name, slug, values in wanted]
        for job in waiting:
            name, close = job.result()
            crowded = crowded or bool(close)
            print("%-24s %s" % (name, "ok" if not close else ""))
            for pair in close:
                print("    %(scene)s: %(gap)s px between %(pair)s, under %(least)s: %(text)s" % pair)
    chain = ["[%d:v]scale=%d:%d:flags=lanczos,setsar=1[f%d]" % (at, WIDE, HIGH, at)
             for at in range(len(wanted))]
    spots = "|".join("%d_%d" % (at % COLUMNS * (WIDE + GAP), at // COLUMNS * (HIGH + GAP))
                     for at in range(len(wanted)))
    chain.append("".join("[f%d]" % at for at in range(len(wanted)))
                 + "xstack=inputs=%d:layout=%s:fill=white" % (len(wanted), spots))
    ffmpeg.ffmpeg(["-y"] + [part for name, _, _ in wanted for part in ("-i", name + ".png")]
                  + ["-filter_complex", ";".join(chain), "-frames:v", "1", "SHEET.png"], cwd=out)
    print(out / "SHEET.png")
    return 1 if crowded else 0


if __name__ == "__main__":
    sys.exit(main())
