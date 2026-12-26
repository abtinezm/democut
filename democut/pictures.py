"""Small JPEG views of a project's media, for somebody to look at.

An AI client chooses scenes by seeing them. What it gets is a copy scaled to
what a model reads well, kept under the project's ``previews`` so that asking
twice costs nothing. The user's own files are only ever opened for reading.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

from democut import ffmpeg, sniff
from democut.plan import format_timecode
from democut.project import MOVING, Project, ProjectError

SIDE = 1100             # pixels of the longest side of a still
SHEET_SIDE = 1400       # a contact sheet holds twelve of them
MIME = "image/jpeg"


class Picture(NamedTuple):
    file: str           # inside the project, as get_file and the HTTP API name it
    path: Path
    caption: str        # said just before the picture: which one is this?


def shrink(source: Path, target: Path, side: int = SIDE, at: Optional[float] = None,
           crop: Optional[Dict[str, float]] = None) -> Path:
    """One frame of ``source``, no larger than ``side``, never enlarged."""
    if target.is_file() and target.stat().st_mtime >= source.stat().st_mtime:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    chain = []
    if crop:
        chain.append("crop=%d:%d:%d:%d" % tuple(int(crop[key]) for key in ("w", "h", "x", "y")))
    chain.append("scale=w='min(iw,%d)':h='min(ih,%d)':force_original_aspect_ratio=decrease"
                 % (side, side))
    ffmpeg.ffmpeg((["-ss", "%.3f" % at] if at is not None else [])
                  + ["-i", str(source), "-vf", ",".join(chain), "-frames:v", "1",
                     "-update", "1", "-q:v", "4", str(target)])
    if not target.is_file():
        raise ProjectError("no picture at %s" % format_timecode(at or 0.0))
    return target


def _slot(project: Project, record: Dict[str, Any], name: str) -> Path:
    return project.folder / "previews" / record["id"] / name


def sheet(project: Project, record: Dict[str, Any]) -> Picture:
    """Twelve moments of a recording, each with its timecode written on it."""
    from democut.render import render_contact_sheet

    source = project.input_path(record, playable=True)
    target = _slot(project, record, "sheet.jpg")
    if not target.is_file():
        media = record["media"]
        columns, rows = (3, 4) if media["width"] >= media["height"] else (6, 2)
        target.parent.mkdir(parents=True, exist_ok=True)
        full = target.with_name("sheet-full.jpg")
        try:
            render_contact_sheet(source, full, columns=columns, rows=rows)
            shrink(full, target, SHEET_SIDE)
        finally:
            if full.exists():
                full.unlink()
    return Picture(project.relative(target), target,
                   "%s: contact sheet, the timecode is on each frame" % record["id"])


def still(project: Project, record: Dict[str, Any], at: Optional[float] = None,
          crop: Optional[Dict[str, float]] = None) -> Picture:
    """A screenshot, or one moment of a recording. ``crop`` is in source pixels."""
    media = record["media"]
    if at is not None and record["kind"] not in MOVING:
        at = None
    if at is None and record["kind"] in MOVING:
        at = media["duration"] / 2.0
    if at is not None:
        if at > media["duration"]:
            raise ProjectError("%s lasts %.2f seconds: there is nothing at %.2f"
                               % (record["id"], media["duration"], at))
        at = min(at, max(0.0, media["duration"] - 0.05))
    if crop and (crop["x"] + crop["w"] > media["width"] or crop["y"] + crop["h"] > media["height"]
                 or crop["w"] < 16 or crop["h"] < 16):
        raise ProjectError("crop: must be at least 16 pixels wide and stay inside the %dx%d "
                           "picture" % (media["width"], media["height"]))
    name = "still"
    if at is not None:
        name += "-%09.3f" % at
    if crop:
        name += "-" + hashlib.sha256(repr(sorted(crop.items())).encode()).hexdigest()[:10]
    target = shrink(project.input_path(record, playable=True),
                    _slot(project, record, name + ".jpg"), at=at, crop=crop)
    caption = record["id"] if at is None else "%s at %s" % (record["id"], format_timecode(at))
    return Picture(project.relative(target), target,
                   caption + (", cropped" if crop else ""))


def of_input(project: Project, record: Dict[str, Any], at: Sequence[float] = (),
             crop: Optional[Dict[str, float]] = None) -> List[Picture]:
    """What to show of an input when nothing more precise was asked."""
    if record["kind"] in (sniff.IMAGE,):
        return [still(project, record, crop=crop)]
    if at or crop:
        return [still(project, record, moment, crop) for moment in (at or [None])]
    return [sheet(project, record)]


def of_output(project: Project, folder: Path, at: Sequence[float] = ()) -> List[Picture]:
    """The cover and the contact sheet of a render, or the moments asked for."""
    found = []
    kept = folder / "stills"
    if at:
        video = folder / "final.mp4"
        length = ffmpeg.probe(video).duration or 0.0
        for moment in at:
            if moment >= length:
                raise ProjectError("the video lasts %.2f seconds: there is nothing at %.2f"
                                   % (length, moment))
            target = shrink(video, kept / ("still-%09.3f.jpg" % moment), at=moment)
            found.append(Picture(project.relative(target), target,
                                 "the video at %.2f seconds" % moment))
        return found
    if (folder / "cover.png").is_file():
        target = shrink(folder / "cover.png", kept / "cover.jpg", 900)
        found.append(Picture(project.relative(target), target, "the cover"))
    video = folder / "final.mp4"
    if video.is_file():
        target = kept / "sheet.jpg"
        if not target.is_file():
            from democut.render import render_contact_sheet
            full = kept / "sheet-full.jpg"
            try:
                render_contact_sheet(video, full, columns=6, rows=2)
                shrink(full, target, SHEET_SIDE)
            finally:
                if full.exists():
                    full.unlink()
        found.append(Picture(project.relative(target), target,
                             "twelve moments of the video, in order"))
    return found
