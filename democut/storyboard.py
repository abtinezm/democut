"""One real still per scene of a plan: the Studio's storyboard and live preview.

A plan is hard to judge as text, and a render takes minutes. Here every scene is
drawn once by the components the render uses, with the user's own media, all in
one call to Remotion: starting it costs more than the drawing. The stills are
kept under a name made from everything they show, so asking again, or going back
to an earlier look, costs nothing.
"""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from democut import __version__, activity, ffmpeg, motion, node, stage
from democut import platform_support as plat
from democut import render as render_module
from democut import style as style_module
from democut import style_board, web_assets
from democut.plan import EditPlan
from democut.project import Project

INDEX = "story.json"
PANEL_W, PANEL_H, GAP, TOP = 540, 960, 24, 80      # motion/src/StyleBoard.tsx
MAX_PANELS = 14
KEPT = 40               # boards kept in one project
LOOKED_AT = 0.72        # of a scene: settled, and before it leaves


def moment(props: Dict[str, Any], scene: Dict[str, Any]) -> int:
    """The frame that stands for a scene: late, and in the middle of a word."""
    # The next scene comes in over the end of this one.
    last = min([scene["from"] + scene["durationInFrames"]]
               + [item["from"] for item in props["scenes"] if item["from"] > scene["from"]]) - 1
    wanted = min(last, scene["from"] + int(scene["durationInFrames"] * LOOKED_AT))
    words = [word for pop in props["captions"] if pop["scene"] == scene["id"]
             for word in pop["words"] if word["to"] - word["from"] >= 4]
    if words:
        spoken = min(words, key=lambda word: abs(word["from"] - wanted))
        middle = (spoken["from"] + spoken["to"]) // 2
        if middle <= last and abs(middle - wanted) < scene["durationInFrames"] * 0.25:
            return middle
    return wanted


def _variant(raw: Dict[str, Any], index: int) -> Dict[str, Any]:
    """The same video, shortened, opening on another hook."""
    proof = next((scene for scene in raw["scenes"][1:]
                  if scene["type"] in ("capture", "terminal", "artifact")), raw["scenes"][0])
    built = {key: value for key, value in raw.items() if key != "hook_variants"}
    # Its own id: a frozen panel is staged under the name of its scene.
    built["scenes"] = [dict(copy.deepcopy(raw["hook_variants"][index]), id="variant-%d" % index),
                       dict(copy.deepcopy(proof), id="proof"), raw["scenes"][-1]]
    return built


def short_hash(value: Any) -> str:
    told = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(told.encode("utf-8")).hexdigest()[:16]


def _key(raw: Dict[str, Any], records: Sequence[Dict[str, Any]], photos: Sequence[str],
         scenes: Optional[Sequence[str]]) -> str:
    media = [[item["id"], item.get("added"), item["bytes"]] for item in records]
    return short_hash([__version__, raw, media, list(photos), list(scenes or [])])


def _forget_old(folder: Path) -> None:
    boards = sorted((item for item in folder.iterdir() if item.is_dir()),
                    key=lambda item: item.stat().st_mtime, reverse=True)
    for old in boards[KEPT:]:
        shutil.rmtree(str(old), ignore_errors=True)


def draw(project: Project, look: Optional[Dict[str, Any]] = None,
         scenes: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    """The stills of the current plan, in ``look`` instead of the project's own.

    ``scenes`` limits it to some, for a preview that has to be quick. Without a
    plan there is nothing to draw: the caller shows the sample board instead.
    """
    raw, plan = project.validate(project.plan())
    values = project.data["style"] if look is None else look
    raw = dict(raw, style=dict(values))
    library = web_assets.Library.for_plan(plan, allow_network=look is None)
    if look is None:
        # The plan asks for these pictures: they are found once, here or by the render.
        activity.stage(0.0, 0.1, "looking for the pictures the plan asks for")
        library.ensure(plan)
    folder = project.folder / "previews" / "story" / _key(
        raw, project.data["inputs"], sorted(library.records), scenes)
    index = folder / INDEX
    if index.is_file():
        index.touch()       # the most recently looked at are the ones kept
        return json.loads(index.read_text(encoding="utf-8"))
    folder.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="democut-story-")).resolve()
    try:
        told = _draw(project, raw, scratch, folder, scenes)
    finally:
        shutil.rmtree(str(scratch), ignore_errors=True)
    plat.write_text(index, json.dumps(told, ensure_ascii=False))
    _forget_old(folder.parent)
    return told


def _prepared(raw: Dict[str, Any], base: Path, work: Path, staging: stage.Staging
              ) -> Tuple[Dict[str, Any], List[str]]:
    plan = EditPlan(raw, base_dir=str(base))
    preset, notices = render_module.preset_for(plan)
    work.mkdir(parents=True, exist_ok=True)
    # Silent, and with the pictures already found: a preview must not wait for either.
    built = motion.prepare(plan, preset, work, staging, "none", None, allow_network=False).built
    built.props["audio"] = None
    return built.props, notices


def _draw(project: Project, raw: Dict[str, Any], scratch: Path, folder: Path,
          only: Optional[Sequence[str]]) -> Dict[str, Any]:
    activity.stage(0.1, 0.3, "laying the scenes out")
    base = project.folder / "plan"
    staging = stage.Staging(scratch / "public")
    video, notices = _prepared(raw, base, scratch / "work", staging)
    fps = float(video["output"]["fps"])
    shown = []      # type: List[Dict[str, Any]]
    panels = []     # type: List[Dict[str, Any]]
    for scene in video["scenes"]:
        if only and scene["id"] not in only:
            continue
        shown.append({"id": scene["id"], "start": round(scene["from"] / fps, 2),
                      "duration": round(scene["durationInFrames"] / fps, 2)})
        panels.append({"label": scene["id"], "frame": moment(video, scene)})
    others = []
    for number in range(len(raw.get("hook_variants") or []) if not only else 0):
        props, _ = _prepared(_variant(raw, number), base, scratch / ("variant-%d" % number),
                             staging)
        opening = props["scenes"][0]
        shown.append({"id": raw["hook_variants"][number]["id"], "variant": number, "start": 0.0,
                      "duration": round(opening["durationInFrames"] / fps, 2)})
        panels.append({"label": opening["id"], "frame": moment(props, opening), "other": number})
        others.append(props)
    shown, panels = shown[:MAX_PANELS], panels[:MAX_PANELS]

    activity.stage(0.3, 0.95, "drawing the scenes")
    props_file, board = scratch / "board.json", scratch / "board.png"
    plat.write_text(props_file, json.dumps(
        {"video": video, "others": others, "panels": panels, "caption": ""}, ensure_ascii=False))
    node.run_remotion(["still", node.BOARD_ID, str(board), "--props=" + str(props_file),
                       "--public-dir=" + str(scratch / "public"), "--log=error"])
    for at, item in enumerate(shown):
        name = "%02d.jpg" % at
        ffmpeg.ffmpeg(["-i", str(board), "-vf", "crop=%d:%d:%d:%d" % (
            PANEL_W, PANEL_H, GAP + at * (PANEL_W + GAP), TOP), "-frames:v", "1", "-update", "1",
            "-q:v", "3", str(folder / name)])
        item["file"] = project.relative(folder / name)
    return {"scenes": [item for item in shown if "variant" not in item],
            "hooks": [item for item in shown if "variant" in item],
            "duration": round(video["output"]["durationInFrames"] / fps, 2),
            "notes": notices, "sample": False}


def sample(project: Project, look: Dict[str, Any]) -> Dict[str, Any]:
    """The four frames of the sample video, for a project without a plan."""
    folder = project.folder / "previews" / "story" / (
        "sample-" + short_hash([__version__, look]))
    index = folder / INDEX
    if index.is_file():
        return json.loads(index.read_text(encoding="utf-8"))
    activity.stage(0.05, 0.95, "drawing the sample")
    board, notices = style_board.render(style_module.merge(look, {}), folder)
    scenes = []
    for at, name in enumerate(("hook", "proof", "sticker", "end")):
        still = folder / ("%02d.jpg" % at)
        ffmpeg.ffmpeg(["-i", str(board), "-vf", "crop=%d:%d:%d:%d" % (
            PANEL_W, PANEL_H, GAP + at * (PANEL_W + GAP), TOP), "-frames:v", "1", "-update", "1",
            "-q:v", "3", str(still)])
        scenes.append({"id": name, "start": 0.0, "duration": 0.0,
                       "file": project.relative(still)})
    told = {"scenes": scenes, "hooks": [], "duration": 0.0, "notes": notices, "sample": True}
    plat.write_text(index, json.dumps(told, ensure_ascii=False))
    _forget_old(folder.parent)
    return told
