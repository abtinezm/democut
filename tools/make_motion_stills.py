"""Render the four frames that decide whether the motion engine looks right.

    python tools/make_motion_stills.py examples/cli/edit-plan.json --name cli
    (Windows: py tools\\make_motion_stills.py examples\\cli\\edit-plan.json --name cli)

The hook, the proof, the middle of a transition and the end card, straight out
of ``npx remotion still`` -- no encode, no decode, seconds instead of a minute.
This is the loop to iterate the design in; ``democut qa`` is what judges the
real export afterwards.

Output (git-ignored):
    exports/stills/<name>/{hook,proof,transition,end}.png
    exports/stills/<name>/phone/<same>.png   (360 px wide, as a feed shows it)
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from democut import ffmpeg, motion, node  # noqa: E402
from democut.plan import PROOF_TYPES, EditPlan, PlanError  # noqa: E402

PHONE_WIDTH = 360


def pick_frames(props: dict) -> dict:
    """The four moments worth looking at, as absolute composition frames."""
    scenes = props["scenes"]
    last = props["output"]["durationInFrames"] - 1
    hook = scenes[0]
    spots = {"hook": min(last, hook["from"] + hook["durationInFrames"] // 2)}

    proof = next((scene for scene in scenes[1:]
                  if scene["type"] in PROOF_TYPES), None) or scenes[0]
    spots["proof"] = min(last, proof["from"]
                         + int(proof["durationInFrames"] * 0.85))

    if props["transitions"]:
        spec = props["transitions"][0]
        after = next(scene for scene in scenes if scene["id"] == spec["after"])
        end_of_scene = after["from"] + after["durationInFrames"]
        spots["transition"] = min(last, end_of_scene - spec["durationInFrames"] // 2)
    else:
        spots["transition"] = min(last, scenes[0]["durationInFrames"])

    spots["end"] = max(0, last - 12)
    return spots


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python tools/make_motion_stills.py",
        description="Render hook/proof/transition/end stills with Remotion.",
    )
    parser.add_argument("plan")
    parser.add_argument("--name", default=None,
                        help="sub-directory under exports/stills (default: the "
                             "plan's project)")
    parser.add_argument("--voice-engine", default="none",
                        choices=["auto", "say", "sapi", "files", "none"],
                        help="only affects the timeline, never the pixels")
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    status = node.describe()
    if not status["available"]:
        print("motion engine unavailable: %s" % status["reason"], file=sys.stderr)
        return 1
    try:
        plan = EditPlan.load(args.plan)
    except PlanError as exc:
        for problem in exc.problems:
            print("  - %s" % problem, file=sys.stderr)
        return 1

    name = args.name or plan.project
    out_dir = REPO_ROOT / "exports" / "stills" / name
    phone_dir = out_dir / "phone"
    work = REPO_ROOT / "exports" / "stills" / (".props-" + name)
    if work.exists():
        shutil.rmtree(str(work))
    out_dir.mkdir(parents=True, exist_ok=True)
    phone_dir.mkdir(parents=True, exist_ok=True)

    written = motion.write_props(plan, work, voice_engine=args.voice_engine)
    props = json.loads((Path(written["props"])).read_text(encoding="utf-8"))
    spots = pick_frames(props)

    for label, frame in spots.items():
        target = out_dir / ("%s.png" % label)
        node.run_remotion(
            ["still", node.COMPOSITION_ID, str(target.resolve()),
             "--frame=%d" % frame,
             "--props=" + written["props"],
             "--public-dir=" + written["public"],
             "--log=error"]
        )
        ffmpeg.ffmpeg(["-i", str(target), "-vf",
                       "scale=%d:-2:flags=lanczos" % PHONE_WIDTH,
                       str((phone_dir / target.name).resolve())])
        print("%-11s frame %4d  %.2fs  -> %s"
              % (label, frame, frame / float(props["output"]["fps"]), target))

    shutil.rmtree(str(work), ignore_errors=True)
    print("phone-sized previews -> %s" % phone_dir)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
