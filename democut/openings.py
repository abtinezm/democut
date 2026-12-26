"""The same video with several openings, and only the openings drawn each time.

A version differs from its neighbour in its first scene and in the second one,
where the first voice may still be speaking. Once the third scene is alone on
screen every frame is the same. That end is drawn once, kept with the other pieces
of the last render, and joined behind each opening without encoding it again.
The sound is mixed whole for every version, so no word or beat is cut at the join.

An opening may be longer than another, and some looks count the film: a playhead,
a walking creature, a timecode. Those run on the clock of the film the end was
drawn in, so they pass the join without a jump. A difference of half a second
makes such a strip start a little later or a little faster; nothing else shows it.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from democut import cache as cache_module
from democut import ffmpeg
from democut import platform_support as plat
from democut.project import ProjectError

KIND = "ends"
SHARED = 2      # the first scene whose voice no longer waits for the opening's
# What a film says of itself as a whole, and the opening may change.
_WHOLE = ("audio", "cover", "captions", "scenes", "transitions", "clock")


def opened_by(plan: Dict[str, Any], wanted: str) -> Dict[str, Any]:
    """The plan with that variant as its opening, and the old opening among the variants."""
    made = copy.deepcopy(plan)
    variants, opening = made.get("hook_variants") or [], made["scenes"][0]
    if wanted == opening["id"]:
        return made
    at = next((index for index, item in enumerate(variants) if item["id"] == wanted), None)
    if at is None:
        raise ProjectError("no opening %r: there are %s" % (wanted, ", ".join(
            [opening["id"]] + [item["id"] for item in variants])), "not_found")
    # The scene keeps its id, which comments refer to; the variant gives its own away.
    made["scenes"][0] = dict(variants[at], id=opening["id"])
    variants[at] = dict(opening, id=wanted)
    return made


def names(plan: Dict[str, Any]) -> List[str]:
    """The openings a plan has: the one on air, then the others."""
    return [plan["scenes"][0]["id"]] + [item["id"] for item in plan.get("hook_variants") or []]


def joint(props: Dict[str, Any]) -> Optional[int]:
    """The first frame that no longer shows the opening, or None: the film is too short."""
    scenes, transitions = props["scenes"], props["transitions"]
    if len(scenes) <= SHARED:
        return None
    over = next((item["durationInFrames"] for item in transitions
                 if item["after"] == scenes[SHARED - 1]["id"]), 0)
    at = scenes[SHARED]["from"] + over
    return at if at < props["output"]["durationInFrames"] - 1 else None


def _drawing() -> str:
    """The program that draws: an end drawn by another one is not the same end."""
    from democut import node

    known = hashlib.sha256()
    folder = node.project_dir()
    for path in sorted((folder / "src").rglob("*")) + [folder / "package-lock.json"]:
        if path.is_file():
            known.update(path.relative_to(folder).as_posix().encode("utf-8"))
            known.update(path.read_bytes())
    return known.hexdigest()


def _digest(path: Path) -> str:
    known = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            known.update(block)
    return known.hexdigest()


def end_key(props: Dict[str, Any], public: Path, settings: Any) -> str:
    """Everything that shows after the joint, counted from the scene it is in."""
    cut, zero = joint(props), props["scenes"][SHARED]["from"]

    def media(value: Any) -> Any:
        """The names in the public folder follow the order of the scenes: files do not."""
        if isinstance(value, dict):
            return {key: media(item) for key, item in value.items()}
        if isinstance(value, list):
            return [media(item) for item in value]
        if isinstance(value, str) and value.startswith("media/"):
            return _digest(public / value)
        return value

    def moved(item: Dict[str, Any]) -> Dict[str, Any]:
        """A scene, counted from there. A caption's words count from the film's start too."""
        given = dict(item, **{"from": item["from"] - zero})
        if item.get("timecode") == item["from"]:
            given["timecode"] = "the film's"
        return given

    def said(pop: Dict[str, Any]) -> Dict[str, Any]:
        return dict(moved(pop), words=[moved(dict(word, to=word["to"] - zero))
                                       for word in pop["words"]],
                    tones=[dict(tone, at=tone["at"] - zero) for tone in pop["tones"]])

    seen = {key: value for key, value in props.items() if key not in _WHOLE}
    seen["output"] = dict(props["output"], durationInFrames=props["output"]["durationInFrames"] - zero)
    seen["timeline"] = dict(props["timeline"], wave=bool(props["timeline"]["wave"]))
    seen["scenes"] = [moved(scene) for scene in props["scenes"][SHARED:]]
    seen["captions"] = [said(pop) for pop in props["captions"]
                        if pop["from"] + pop["durationInFrames"] > cut]
    seen["transitions"] = [props["transitions"][SHARED - 1]["durationInFrames"]] \
        + props["transitions"][SHARED:]
    look = props["theme"].get("look") or {}
    if look.get("slug") == "breaking-news":     # its ticker runs through the figures of every scene
        seen["ticker"] = [[scene["overlays"], scene.get("rows")]
                          for scene in props["scenes"][:SHARED]]
    return cache_module.content_key([media(seen), settings, _drawing()])


def _on_clock(props: Dict[str, Any], end: Dict[str, Any]) -> Dict[str, Any]:
    """The opening's own drawing, counting like the film its end was drawn in."""
    shift = end["from"] - props["scenes"][SHARED]["from"]
    made = copy.deepcopy(props)
    made["clock"] = {"shift": shift, "total": end["total"]}
    made["timeline"]["wave"] = end["wave"]
    for scene in made["scenes"][1:]:
        if scene["timecode"] == scene["from"]:
            scene["timecode"] = max(0, scene["timecode"] + shift)
    return made


def draw(props: Dict[str, Any], public: Path, work: Path, output: Path,
         render: Callable[[Path, Path, str], None], cache: cache_module.RenderCache,
         settings: Any) -> bool:
    """Draw a film in two pieces and join them. True when its end was drawn before.

    ``render(props, output, frames)`` draws a range of frames without sound.
    """
    cut, total = joint(props), props["output"]["durationInFrames"]
    if cut is None:
        raise ValueError("this film has no end to share")
    key, name = end_key(props, public, settings), props["scenes"][SHARED]["id"]
    end, told = work / "end.mp4", work / "end.json"
    reused = (cache.fetch(KIND, name, key, ".json", told)
              and cache.fetch(KIND, name, key, ".mp4", end))
    whole = work / "props.json"
    if not reused:
        plat.write_text(told, json.dumps({
            "from": props["scenes"][SHARED]["from"], "total": total,
            "wave": props["timeline"]["wave"]}) + "\n")
        render(whole, end, "%d-%d" % (cut, total - 1))
        cache.store(KIND, name, key, ".mp4", end)
        cache.store(KIND, name, key, ".json", told)
    clocked = work / "opening.json"
    plat.write_text(clocked, json.dumps(_on_clock(
        props, json.loads(told.read_text(encoding="utf-8"))), ensure_ascii=False) + "\n")
    opening = work / "opening.mp4"
    render(clocked, opening, "0-%d" % (cut - 1))
    _join(opening, end, work, output, total, props["output"]["fps"],
          public / props["audio"] if props["audio"] else None)
    return bool(reused)


def _join(opening: Path, end: Path, work: Path, output: Path, frames: int, fps: int,
          sound: Optional[Path]) -> None:
    """Both pieces, copied one behind the other, under one soundtrack."""
    listed = work / "pieces.txt"
    plat.write_text(listed, "".join("file '%s'\n" % piece.name for piece in (opening, end)))
    seconds = "%.6f" % (frames / float(fps))
    heard = ["-i", str(sound)] if sound else [
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
    ffmpeg.ffmpeg(["-f", "concat", "-i", listed.name] + heard +
                  ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-af", "apad", "-c:a", "aac",
                   "-b:a", "160k", "-ar", "48000", "-ac", "2", "-t", seconds, str(output)],
                  cwd=work)
