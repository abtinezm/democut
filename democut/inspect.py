"""``democut inspect``: read a rush without touching it.

Reports metadata, rotation and the real duration, and builds a timestamped
contact sheet so the timecodes in an edit plan can be chosen by looking at
frames. The source file is only ever opened for reading -- nothing is written
next to it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from democut import ffmpeg
from democut import platform_support as plat
from democut.plan import format_timecode


def inspect_source(
    source,
    out_dir=None,
    columns: int = 4,
    rows: int = 3,
    exact_duration: bool = True,
) -> Dict:
    """Describe a media file and, when ``out_dir`` is given, build its sheet."""
    source = Path(source)
    info = ffmpeg.probe(source, exact_duration=exact_duration)
    video = info.video
    display = info.display_size()

    report = {
        "source": str(source.resolve()),
        "media": info.to_dict(),
        "duration_timecode": format_timecode(info.duration or 0.0),
        "notes": [],
        "contact_sheet": None,
    }  # type: Dict

    if not video:
        report["notes"].append("no video stream: only a terminal or artifact "
                               "scene can use this file")
    else:
        if video.rotation:
            report["notes"].append(
                "rotation metadata %+g degrees: FFmpeg applies it on decode, so "
                "mask and zoom coordinates are in the %dx%d displayed frame, not "
                "the %dx%d stored one"
                % (video.rotation, display[0], display[1], video.width, video.height)
            )
        if display and display[0] >= display[1]:
            report["notes"].append(
                "landscape source (%dx%d): the studio preset contains it inside "
                "the card, it is never cropped to fill the vertical frame"
                % display
            )
    if not info.has_audio:
        report["notes"].append("no audio stream: the capture contributes no sound, "
                               "the voice-over carries the video")
    if info.probed_with != "ffprobe":
        report["notes"].append(
            "ffprobe is not installed: metadata parsed from `ffmpeg -i` output"
        )
    if info.duration_source == "full decode":
        report["notes"].append(
            "container duration was missing or wrong, measured by decoding the file"
        )

    if out_dir is not None:
        out_dir = Path(out_dir)
        plat.protect_inputs([source], out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        from democut.render import render_contact_sheet

        sheet = out_dir / "contact-sheet.jpg"
        report["contact_sheet"] = render_contact_sheet(
            source, sheet, columns=columns, rows=rows
        )
        report["contact_sheet"]["path"] = str(sheet.resolve())
        report["notes"].append(
            "contact sheet written to %s -- DemoCut cannot look at it; read the "
            "timecodes off it yourself, or pass them in by hand" % sheet
        )
        plat.write_text(
            out_dir / "inspect.json",
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        )
    return report


def format_report(report: Dict) -> str:
    """Human-readable version of :func:`inspect_source`."""
    media = report["media"]
    lines = [
        "source     : %s" % report["source"],
        "probed with: %s" % media["probed_with"],
        "duration   : %s (%s)" % (report["duration_timecode"], media["duration_source"]),
    ]
    size = media.get("display_size")
    if size:
        lines.append("displayed  : %dx%d" % (size[0], size[1]))
    for stream in media["streams"]:
        if stream["type"] == "video":
            lines.append(
                "video      : %s %sx%s @ %s fps, %s, rotation %+g"
                % (stream["codec"], stream["width"], stream["height"],
                   stream["fps"], stream["pix_fmt"], stream["rotation"])
            )
        else:
            lines.append(
                "audio      : %s %s Hz %s"
                % (stream["codec"], stream["sample_rate"], stream["channels"] or "")
            )
    if not media["streams"]:
        lines.append("streams    : none found")
    if report.get("contact_sheet"):
        sheet = report["contact_sheet"]
        lines.append(
            "sheet      : %s (%s, one frame every %.2fs)"
            % (sheet.get("path", "?"), sheet["grid"], sheet["interval"])
        )
    for note in report["notes"]:
        lines.append("note       : %s" % note)
    return "\n".join(lines)
