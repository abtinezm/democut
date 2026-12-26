"""``democut qa``: decide whether an export is really postable.

Every check runs against the produced file, not against what the renderer
believes it produced: the video is decoded end to end, frames are read as
pixels, the loudness is measured, the subtitle file is parsed back.

Three outcomes, and ``pass`` is never the default:

``pass``          every check passed.
``needs_review``  nothing is broken but something needs human eyes.
``fail``          the export is not postable.

A check that cannot run (missing input, FFmpeg error) is ``needs_review``,
never a silent success.
"""

from __future__ import annotations

import json
import re
import tempfile
from concurrent import futures
from pathlib import Path
from typing import Dict, List, Optional

from democut import (EXPORT, activity, captions, clearance, ffmpeg, lengths, rhythm, speech,
                     venvs)
from democut import platform_support as plat
from democut import platforms
from democut import text as text_module
from democut.plan import (MAX_HOOK_END, MAX_PROOF_START, PROOF_TYPES,
                          _SOURCE_HINT_RE)

PASS = "pass"
REVIEW = "needs_review"
FAIL = "fail"

_RANK = {PASS: 0, REVIEW: 1, FAIL: 2}

# Loudness window around the target. Wide enough for speech, tight enough to
# catch a track that was never normalised.
LOUDNESS_TOLERANCE = 3.0
MIN_TRUE_PEAK_HEADROOM = -0.5
# ebur128 bottoms out here; anything at or below it is silence.
SILENCE_FLOOR_LUFS = -60.0

# A frame darker/flatter than this is almost certainly blank.
MIN_FRAME_STDDEV = 6.0
MIN_FRAME_MEAN = 3.0
# A correctly masked rectangle is a flat fill.
MAX_MASK_STDDEV = 3.0
# How far the paper grain may pull a pixel of the cover's margin off its ground.
MAX_COVER_GRAIN = 40

# -- legibility ------------------------------------------------------------
# TikTok plays a 1080x1920 upload at roughly 360 px wide in a feed, a third of
# the authored size. 36 px here is 12 px there, which is about where Barlow
# stops being readable at arm's length. The source label is a disclosure
# stamp, not narration, and is held to its own floor instead of being hidden.
MIN_BODY_TEXT_PX = 36
MIN_FINE_PRINT_PX = 26
PREVIEW_WIDTH = 360

# How much of the frame the proof must occupy. The stage in every shipped
# preset is 54-61% of the frame; a proof that lands under this is back to
# floating in empty space.
MIN_PROOF_AREA_RATIO = 0.40
# The same thing measured on the decoded frame instead of the plan: inside
# the stage band, the bounding box of everything that is not the flat
# background colour. It runs a little under the declared card (a card has
# margins) but tracks it closely, so two bars apply:
#   * under this, the proof really is small -- needs_review, like the
#     declared floor, because a 16:9 rush contained in a vertical frame
#     cannot do better and BRIEF.md requires `contain` as the safe default;
#   * further than this below what the render report *claims*, the report is
#     overstating what was drawn, which is a broken export, not a judgement
#     call. An absolute gap rather than a ratio: the margins a card adds cost
#     a few points of frame area whatever the card's size.
MIN_PROOF_INK_RATIO = 0.30
MAX_DECLARED_GAP = 0.20
# How tall the proof's window must stand in the frame: the 62% the owner asked
# for. It measures the window, not the part of it a camera is looking at.
MIN_PROOF_HEIGHT_RATIO = 0.62
# A pixel this far from the background's own level counts as content.
INK_TOLERANCE = 10

# -- speech ----------------------------------------------------------------
# Share of the script a transcriber may miss before somebody has to listen.
MAX_WORD_ERROR_RATE = 0.15


class Check(object):
    def __init__(self, name: str, status: str, detail: str, data: Optional[Dict] = None):
        self.name = name
        self.status = status
        self.detail = detail
        self.data = data or {}

    def to_dict(self) -> Dict:
        return {
            "check": self.name,
            "status": self.status,
            "detail": self.detail,
            "data": self.data,
        }


class Report(object):
    def __init__(self, target: Path):
        self.target = Path(target)
        self.checks = []  # type: List[Check]

    def add(self, name: str, status: str, detail: str, data: Optional[Dict] = None):
        self.checks.append(Check(name, status, detail, data))
        return self.checks[-1]

    @property
    def status(self) -> str:
        if not self.checks:
            return REVIEW
        return max((check.status for check in self.checks), key=lambda s: _RANK[s])

    def failures(self) -> List[Check]:
        return [check for check in self.checks if check.status != PASS]

    def to_dict(self) -> Dict:
        return {
            "target": str(self.target.resolve()),
            "status": self.status,
            "counts": {
                status: sum(1 for check in self.checks if check.status == status)
                for status in (PASS, REVIEW, FAIL)
            },
            "checks": [check.to_dict() for check in self.checks],
            "platform": plat.describe(),
            "ffprobe_available": ffmpeg.find_ffprobe() is not None,
        }

    def format(self) -> str:
        symbol = {PASS: "ok  ", REVIEW: "??  ", FAIL: "FAIL"}
        lines = ["QA %s -- %s" % (self.status.upper(), self.target)]
        for check in self.checks:
            lines.append("  [%s] %-18s %s" % (symbol[check.status], check.name,
                                              check.detail))
        return "\n".join(lines)


# --------------------------------------------------------------------------
# Individual checks
# --------------------------------------------------------------------------

def _check_streams(report: Report, info: ffmpeg.MediaInfo) -> None:
    video, audio = info.video, info.audio
    problems = []
    data = {}
    if not video:
        problems.append("no video stream")
    else:
        size = info.display_size()
        data["video"] = video.to_dict()
        if size != (EXPORT["width"], EXPORT["height"]):
            problems.append("size %s, expected %dx%d"
                            % (size, EXPORT["width"], EXPORT["height"]))
        if video.codec != EXPORT["video_codec"]:
            problems.append("codec %s, expected %s" % (video.codec, EXPORT["video_codec"]))
        if video.pix_fmt != EXPORT["pix_fmt"]:
            problems.append("pixel format %s, expected %s"
                            % (video.pix_fmt, EXPORT["pix_fmt"]))
        if video.fps is None or abs(video.fps - EXPORT["fps"]) > 0.05:
            problems.append("%s fps, expected %d" % (video.fps, EXPORT["fps"]))
    if not audio:
        problems.append("no audio stream")
    else:
        data["audio"] = audio.to_dict()
        if audio.codec != EXPORT["audio_codec"]:
            problems.append("audio codec %s, expected %s"
                            % (audio.codec, EXPORT["audio_codec"]))
        if audio.sample_rate != EXPORT["audio_rate"]:
            problems.append("audio %s Hz, expected %d Hz"
                            % (audio.sample_rate, EXPORT["audio_rate"]))
    if problems:
        report.add("streams", FAIL, "; ".join(problems), data)
    else:
        report.add("streams", PASS,
                   "H.264 %dx%d yuv420p %d fps + AAC %d Hz"
                   % (EXPORT["width"], EXPORT["height"], EXPORT["fps"],
                      EXPORT["audio_rate"]), data)


def _check_decode(report: Report, target: Path, info: ffmpeg.MediaInfo) -> None:
    decoded = ffmpeg.decode_fully(target)
    expected = int(round((info.duration or 0) * EXPORT["fps"]))
    data = {"frames": decoded["frames"], "expected_frames": expected,
            "errors": decoded["errors"]}
    if decoded["returncode"] != 0:
        report.add("decode", FAIL, "full decode failed", data)
        return
    if decoded["errors"]:
        report.add("decode", FAIL,
                   "decoder reported %d problem(s): %s"
                   % (len(decoded["errors"]), decoded["errors"][0]), data)
        return
    if decoded["frames"] is None:
        report.add("decode", REVIEW, "could not read a frame count", data)
        return
    if abs(decoded["frames"] - expected) > 3:
        report.add("decode", REVIEW,
                   "decoded %d frames, expected about %d"
                   % (decoded["frames"], expected), data)
        return
    report.add("decode", PASS, "%d frames decoded, no errors" % decoded["frames"], data)


def _check_duration(report: Report, info: ffmpeg.MediaInfo, plan_data: Optional[Dict]) -> None:
    duration = info.duration or 0.0
    # A long version says so in its plan; anything else is held to the short window.
    shortest, longest = lengths.WINDOWS.get((plan_data or {}).get("length"),
                                            lengths.WINDOWS[lengths.SHORT])
    data = {"duration": round(duration, 3), "window": [shortest, longest]}
    if duration <= 0:
        report.add("duration", FAIL, "zero length", data)
    elif duration < shortest:
        report.add("duration", FAIL,
                   "%.2fs is under the %.0fs floor" % (duration, shortest),
                   data)
    elif duration > longest:
        report.add("duration", FAIL,
                   "%.2fs is over the %.0fs ceiling"
                   % (duration, longest), data)
    else:
        report.add("duration", PASS, "%.2fs, inside %.0f-%.0fs"
                   % (duration, shortest, longest), data)


def _check_faststart(report: Report, target: Path) -> None:
    value = ffmpeg.has_faststart(target)
    if value is None:
        report.add("faststart", REVIEW, "could not locate the moov atom")
    elif value:
        report.add("faststart", PASS, "moov before mdat")
    else:
        report.add("faststart", FAIL, "moov after mdat, not ready for streaming")


def _check_audio(report: Report, target: Path, voice_available: Optional[bool]) -> None:
    loudness = ffmpeg.measure_loudness(target)
    integrated = loudness["integrated_lufs"]
    peak = loudness["true_peak_dbfs"]
    data = dict(loudness)
    # ebur128 clamps at -70 LUFS rather than reporting -inf, so silence is a
    # threshold, not a None.
    if integrated is None or integrated <= SILENCE_FLOOR_LUFS:
        expected_silence = voice_available is False
        report.add(
            "audio_level",
            REVIEW if expected_silence else FAIL,
            "track is silent (%s)"
            % ("rendered without a speech engine, as reported"
               if expected_silence
               else "but the voice-over was supposed to be there"),
            data,
        )
        return
    target_lufs = -16.0
    problems = []
    if abs(integrated - target_lufs) > LOUDNESS_TOLERANCE:
        problems.append("%.1f LUFS, expected %.0f +/- %.0f"
                        % (integrated, target_lufs, LOUDNESS_TOLERANCE))
    if peak is not None and peak > MIN_TRUE_PEAK_HEADROOM:
        problems.append("true peak %.1f dBFS leaves no headroom" % peak)
    if problems:
        report.add("audio_level", REVIEW, "; ".join(problems), data)
    else:
        report.add("audio_level", PASS,
                   "%.1f LUFS, true peak %.1f dBFS"
                   % (integrated, peak if peak is not None else 0.0), data)


def _check_captions(report: Report, srt_path: Path, duration: float) -> None:
    if not srt_path.is_file():
        report.add("captions", FAIL, "captions.srt is missing")
        return
    try:
        raw = srt_path.read_bytes()
        raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        report.add("captions", FAIL, "captions.srt is not valid UTF-8: %s" % exc)
        return
    try:
        cues = captions.parse_srt(srt_path)
    except ValueError as exc:
        report.add("captions", FAIL, "captions.srt does not parse: %s" % exc)
        return
    if not cues:
        report.add("captions", FAIL, "no cues")
        return

    problems = []
    for index, cue in enumerate(cues):
        if len(cue.lines) > captions.MAX_LINES:
            problems.append("cue %d has %d lines" % (index + 1, len(cue.lines)))
        if cue.end <= cue.start:
            problems.append("cue %d ends before it starts" % (index + 1))
        if cue.duration < captions.MIN_CUE_DURATION - 0.01:
            problems.append("cue %d lasts %.2fs" % (index + 1, cue.duration))
        if cue.end > duration + 0.2:
            problems.append("cue %d runs past the end of the video" % (index + 1))
        if index and cue.start < cues[index - 1].end - 0.001:
            problems.append("cue %d overlaps cue %d" % (index + 1, index))
    covered = sum(cue.duration for cue in cues)
    data = {
        "cues": len(cues),
        "coverage": round(covered / duration, 3) if duration else 0,
        "has_accents": any(
            any(ord(char) > 127 for char in cue.text) for cue in cues
        ),
    }
    if problems:
        report.add("captions", FAIL, "; ".join(problems[:4]), data)
    elif data["coverage"] < 0.45:
        report.add("captions", REVIEW,
                   "subtitles cover only %.0f%% of the video"
                   % (100 * data["coverage"]), data)
    else:
        report.add("captions", PASS,
                   "%d cues, %.0f%% coverage, 2 lines max"
                   % (len(cues), 100 * data["coverage"]), data)


def _frame_check(target: Path, time: float) -> Dict:
    data, width, height = ffmpeg.read_gray_frame(target, time)
    stats = ffmpeg.gray_stats(data)
    stats["time"] = round(time, 3)
    stats["size"] = [width, height]
    return stats


def _check_frames(report: Report, target: Path, duration: float,
                  plan_data: Optional[Dict], frames_dir: Optional[Path],
                  proof_time: Optional[float] = None) -> None:
    """Look at the hook, the proof and the last frame as pixels."""
    if proof_time is None:
        proof_time = _proof_window(plan_data, duration)
    spots = [
        ("hook", min(0.8, duration / 2)),
        ("proof", proof_time),
        ("end", max(0.0, duration - 0.5)),
    ]
    results = {}
    problems = []
    for name, time in spots:
        try:
            stats = _frame_check(target, time)
        except ffmpeg.FFmpegError as exc:
            report.add("frames", REVIEW, "could not read the %s frame: %s" % (name, exc))
            return
        results[name] = stats
        if stats["mean"] < MIN_FRAME_MEAN:
            problems.append("%s frame at %.1fs is black" % (name, time))
        elif stats["stddev"] < MIN_FRAME_STDDEV:
            problems.append("%s frame at %.1fs is flat (stddev %.1f)"
                            % (name, time, stats["stddev"]))
        if frames_dir is not None:
            frames_dir.mkdir(parents=True, exist_ok=True)
            seek = ["-ss", "%.3f" % time] if time > 0 else []
            ffmpeg.ffmpeg(
                seek + ["-i", str(target), "-frames:v", "1",
                        "-update", "1", str(frames_dir / ("%s.png" % name))]
            )
    results["exported_to"] = str(frames_dir) if frames_dir else None
    if problems:
        report.add("frames", FAIL, "; ".join(problems), results)
    else:
        report.add(
            "frames", PASS,
            "hook, proof and end frames all carry picture"
            + (" (saved to %s for a human look)" % frames_dir if frames_dir else ""),
            results,
        )


def _check_editorial(report: Report, plan_data: Optional[Dict]) -> None:
    if not plan_data:
        report.add("editorial", REVIEW, "no edit-plan.json next to the video")
        return
    hook_end = plan_data.get("hook_end")
    proof_start = plan_data.get("proof_start")
    data = {"hook_end": hook_end, "proof_start": proof_start,
            "max_hook_end": MAX_HOOK_END, "max_proof_start": MAX_PROOF_START}
    problems = []
    if hook_end is None or proof_start is None:
        report.add("editorial", REVIEW, "plan does not record hook/proof timing", data)
        return
    if hook_end >= MAX_HOOK_END:
        problems.append("hook runs to %.2fs (limit %.1fs)" % (hook_end, MAX_HOOK_END))
    if proof_start >= MAX_PROOF_START:
        problems.append("proof starts at %.2fs (limit %.1fs)"
                        % (proof_start, MAX_PROOF_START))
    missing_evidence = [
        scene["id"] for scene in plan_data.get("scenes", [])
        if not str(scene.get("evidence", "")).strip()
    ]
    for scene in plan_data.get("scenes", []):
        if (re.search(r"\d", scene.get("voice", ""))
                and not _SOURCE_HINT_RE.search(scene.get("evidence", ""))):
            problems.append("unsourced figure in scene %s" % scene.get("id", "?"))
    if missing_evidence:
        problems.append("no evidence recorded for: %s" % ", ".join(missing_evidence))
    if problems:
        report.add("editorial", REVIEW, "; ".join(problems), data)
    else:
        report.add("editorial", PASS,
                   "hook ends at %.2fs, proof starts at %.2fs, every scene sourced"
                   % (hook_end, proof_start), data)


def _uncovered(box, covered):
    """The largest part of ``[left, top, right, bottom]`` nothing is drawn on."""
    for rect in covered:
        left, top = int(rect["x"]) - 2, int(rect["y"]) - 2
        right = int(rect["x"] + rect["w"]) + 2
        bottom = int(rect["y"] + rect["h"]) + 2
        if left >= box[2] or right <= box[0] or top >= box[3] or bottom <= box[1]:
            continue
        pieces = [[box[0], box[1], box[2], top], [box[0], bottom, box[2], box[3]],
                  [box[0], box[1], left, box[3]], [right, box[1], box[2], box[3]]]
        box = max(pieces, key=lambda p: max(0, p[2] - p[0]) * max(0, p[3] - p[1]))
    return box


def _check_masks(report: Report, target: Path, render_report: Optional[Dict]) -> None:
    """Confirm each privacy mask is really an opaque fill in the output."""
    if not render_report:
        return
    rectangles = []
    cropped_away = []
    hidden = []
    # A before/after scene shows two pictures in turn: `also` is the second.
    placed = [dict(also, scene=entry["scene"], start_time=entry["start_time"],
                   duration=entry["duration"])
              for entry in render_report.get("geometry", [])
              for also in [entry] + entry.get("also", [])]
    for entry in placed:
        projection = entry.get("projection")
        if not entry.get("masks") or not projection:
            continue
        factor = projection["scale"]
        origin_x, origin_y = projection["zoom_origin"]
        offset_x, offset_y = projection["offset"]
        clip_w, clip_h = projection["clip_size"]
        for mask in entry["masks"]:
            x = offset_x + (mask["x"] - origin_x) * factor
            y = offset_y + (mask["y"] - origin_y) * factor
            w = mask["w"] * factor
            h = mask["h"] * factor
            # Shrink by 3 px so the test does not straddle the mask edge.
            left = int(round(x)) + 3
            top = int(round(y)) + 3
            right = left + max(2, int(round(w)) - 6)
            bottom = top + max(2, int(round(h)) - 6)
            # A focus window can crop part of a masked area out of frame. The
            # mask is drawn in source pixels *before* any crop, so the pixels
            # are hidden either way -- but only the visible part can be read
            # back, so that is what gets checked.
            left = max(left, offset_x)
            top = max(top, offset_y)
            right = min(right, offset_x + clip_w)
            bottom = min(bottom, offset_y + clip_h)
            if right - left < 2 or bottom - top < 2:
                cropped_away.append({"scene": entry["scene"], "mask": mask})
                continue
            # The interface chips are drawn over the picture: read the part of
            # the fill they leave visible.
            left, top, right, bottom = _uncovered([left, top, right, bottom],
                                                  projection.get("covered") or [])
            if right - left < 2 or bottom - top < 2:
                hidden.append(entry["scene"])
                continue
            rectangles.append(
                {
                    "scene": entry["scene"],
                    "time": entry["start_time"] + projection.get(
                        "sampled_at", min(0.5, entry["duration"] / 2)),
                    "rect": [left, top, right - left, bottom - top],
                    "clip": [offset_x, offset_y, clip_w, clip_h],
                }
            )
    if not rectangles and not hidden:
        if cropped_away:
            report.add("masks", PASS,
                       "%d masked area(s) fall outside the visible crop and "
                       "were painted over before it" % len(cropped_away),
                       {"cropped_away": cropped_away})
        return
    problems = []
    data = []
    for item in rectangles:
        try:
            pixels, width, _ = ffmpeg.read_gray_frame(target, item["time"],
                                                      crop=tuple(item["rect"]))
        except ffmpeg.FFmpegError as exc:
            report.add("masks", REVIEW, "could not read a masked area: %s" % exc)
            return
        # A mask is flat or hatched: anything off the stripes is the source.
        detail = ffmpeg.hatch_stddev(pixels, width)
        data.append({"scene": item["scene"], "rect": item["rect"],
                     "detail": round(detail, 3), "stats": ffmpeg.gray_stats(pixels)})
        if detail > MAX_MASK_STDDEV:
            problems.append(
                "mask in scene %s still shows detail (stddev %.1f)"
                % (item["scene"], detail)
            )
    if problems:
        report.add("masks", FAIL, "; ".join(problems),
                   {"masks": data, "cropped_away": cropped_away})
    elif hidden:
        report.add("masks", REVIEW,
                   "a masked area sits entirely under the timecode band in: %s -- "
                   "check it by eye" % ", ".join(hidden),
                   {"masks": data, "hidden": hidden})
    else:
        report.add("masks", PASS,
                   "%d masked area(s) are opaque in the render" % len(rectangles),
                   {"masks": data})


def _check_cover(report: Report, cover: Path, render_report: Optional[Dict]) -> None:
    """Nothing on the poster may touch its margin, by layout and by pixels."""
    declared = (render_report or {}).get("cover")
    if not declared or not cover.is_file():
        return                          # the FFmpeg fallback's cover is centred type
    margin = int(declared["safe_margin"])
    width, height = render_report["legibility"]["frame"]
    problems = ["the %s crosses the %d px margin" % (item["name"], margin)
                for item in declared["elements"]
                if item["rect"]["x"] < margin or item["rect"]["y"] < margin
                or item["rect"]["x"] + item["rect"]["w"] > width - margin
                or item["rect"]["y"] + item["rect"]["h"] > height - margin]
    strays = 0
    try:
        for band in ((0, 0, width, margin), (0, height - margin, width, margin),
                     (0, margin, margin, height - 2 * margin),
                     (width - margin, margin, margin, height - 2 * margin)):
            pixels, _, _ = ffmpeg.read_gray_frame(cover, 0, crop=band)
            ground = sorted(pixels)[len(pixels) // 2]
            strays += sum(1 for value in pixels if abs(value - ground) > MAX_COVER_GRAIN)
    except ffmpeg.FFmpegError as exc:
        report.add("cover", REVIEW, "could not read cover.png: %s" % exc)
        return
    if strays:
        problems.append("%d px of the margin are drawn on" % strays)
    data = dict(declared, stray_pixels=strays)
    if problems:
        report.add("cover", FAIL, "; ".join(problems), data)
    else:
        report.add("cover", PASS,
                   "every element sits inside the %d px margin" % margin, data)


def _check_rhythm(report: Report, render_report: Optional[Dict]) -> None:
    """Does something happen often enough to keep a thumb from scrolling?

    Recomputed from the event list rather than trusted from the summary: the
    renderer says what happened when, this decides whether that is enough.
    """
    declared = (render_report or {}).get("rhythm")
    total = float((render_report or {}).get("total_duration") or 0.0)
    if not declared or total <= 0:
        report.add("rhythm", REVIEW,
                   "the render recorded no event timeline: watch the video and "
                   "judge its pace by eye")
        return
    events = declared.get("events") or []
    gap, start = rhythm.longest_gap([float(event["at"]) for event in events], total)
    data = {"longest_gap_s": round(gap, 3), "from_s": round(start, 3),
            "max_gap_s": rhythm.MAX_GAP, "events": len(events)}
    if gap > rhythm.MAX_GAP:
        report.add("rhythm", FAIL,
                   "nothing happens for %.2f s from %.2f s (limit %.1f s)"
                   % (gap, start, rhythm.MAX_GAP), data)
    else:
        report.add("rhythm", PASS,
                   "%d visual events, longest gap %.2f s" % (len(events), gap), data)


def _check_layout(report: Report, render_report: Optional[Dict]) -> None:
    """Does every title have air around it, and does no sticker sit on the proof?

    Measured again from the corners the renderer recorded, frames, tilts and
    tapes included, for the moments two things are on screen together.
    """
    layout = (render_report or {}).get("layout")
    if not layout:
        report.add("layout", REVIEW,
                   "the render recorded no layout: check by eye that no title "
                   "touches a card or a sticker")
        return
    found, least = clearance.crowded(layout), clearance.narrowest(layout)
    data = {"min_gap_px": layout["min_gap"], "narrowest_px": least, "crowded": found}
    if found:
        worst = found[0]
        report.add("layout", FAIL,
                   "scene %s: %s and %s are %.0f px apart (minimum %d), %d pair(s) in all"
                   % (worst["scene"], worst["pair"][0], worst["pair"][1], worst["gap"],
                      worst["least"], len(found)), data)
    else:
        report.add("layout", PASS,
                   "every title keeps its distance from cards and stickers"
                   + ("" if least is None else " (%.0f px at least)" % least), data)


def _proof_window(plan_data: Optional[Dict], duration: float) -> float:
    """A moment late in the demo's main proof scene.

    Late, because terminal lines appear one at a time and sampling at the
    start would judge the proof on a frame that is still empty by design.
    Not the hook, because a hook that opens on the result is itself a proof
    scene, and inspecting it twice would leave the body of the video unseen.
    """
    scenes = (plan_data or {}).get("scenes") or []
    candidates = [scene for scene in scenes[1:]
                  if scene.get("type") in PROOF_TYPES]
    if not candidates:
        candidates = [scene for scene in scenes if scene.get("type") in PROOF_TYPES]
    if not candidates:
        return duration / 2
    scene = candidates[0]
    start = float(scene.get("start_time", 0.0))
    length = float(scene.get("duration", 0.0))
    return min(max(0.0, duration - 0.05), start + (length * 0.85 if length else 0.5))


def _check_legibility(report: Report, target: Path, render_report: Optional[Dict],
                      proof_time: float) -> None:
    """Will a viewer read this on a phone, and is the proof actually big?

    Two halves, kept apart on purpose. The declared half reads the sizes and
    rectangles the renderer recorded. The measured half decodes the real proof
    frame and finds the bounding box of everything that is not flat
    background -- so a renderer that claimed a full-frame proof and drew a
    postage stamp would still be caught here.
    """
    declared = (render_report or {}).get("legibility")
    frame_w, frame_h = (declared or {}).get("frame") or [EXPORT["width"],
                                                         EXPORT["height"]]
    # Measure inside the stage band only. Everything outside it is chrome --
    # the label chip, the captions, the source stamp -- and counting it would
    # make a postage-stamp proof look like a full frame.
    stage = (declared or {}).get("stage") or {
        "x": 0, "y": int(frame_h * 0.15), "w": frame_w, "h": int(frame_h * 0.60)
    }
    measured = None
    try:
        pixels, width, height = ffmpeg.read_gray_frame(
            target, proof_time, scale_width=PREVIEW_WIDTH,
            crop=(stage["x"], stage["y"], stage["w"], stage["h"]),
        )
        box = ffmpeg.content_bbox(pixels, width, height, INK_TOLERANCE)
        if box:
            # Back to a share of the whole frame, so the measured number and
            # the declared one are the same kind of thing.
            scale = stage["w"] / float(width)
            area = (box["w"] * scale) * (box["h"] * scale)
            measured = {
                "stage": stage,
                "preview_size": [width, height],
                "bbox": box,
                "ink_area_ratio": round(area / float(frame_w * frame_h), 4),
                "sampled_at": round(proof_time, 3),
            }
    except ffmpeg.FFmpegError as exc:
        report.add("legibility", REVIEW,
                   "could not read the proof frame to measure it: %s" % exc)
        return

    if not declared:
        report.add(
            "legibility", REVIEW,
            "no render-report.json beside the video, so only the measured "
            "proof area is known"
            + ("" if not measured
               else " (%.0f%% of the frame)" % (100 * measured["ink_area_ratio"])),
            {"measured": measured},
        )
        return

    data = {"declared": declared, "measured": measured,
            "thresholds": {"body_text_px": MIN_BODY_TEXT_PX,
                           "fine_print_px": MIN_FINE_PRINT_PX,
                           "proof_area_ratio": MIN_PROOF_AREA_RATIO,
                           "proof_ink_ratio": MIN_PROOF_INK_RATIO,
                           "max_declared_gap": MAX_DECLARED_GAP,
                           "preview_width": PREVIEW_WIDTH}}
    # Unreadable text, or captions sitting on the proof, is a broken export.
    # A proof that is merely small is an editorial weakness: a 16:9 rush
    # contained in a vertical frame cannot pass the area floor however well it
    # is rendered, and BRIEF.md requires `contain` as the safe default. That
    # is what needs_review is for -- it still withholds the pass.
    problems = []
    concerns = []
    # A maximum hides undersized hooks and artifacts behind one tall card.
    # Check each proof scene, including the hook, against the brief, whichever
    # engine drew it.
    small = [item["scene"] for item in declared.get("proof_scenes", [])
             if item.get("height_ratio", 0) < MIN_PROOF_HEIGHT_RATIO]
    if small:
        concerns.append("proof height under %.0f%% in: %s"
                        % (100 * MIN_PROOF_HEIGHT_RATIO, ", ".join(small)))
    if declared.get("engine") == "motion":
        if declared.get("hook_on_first_frame") is False:
            concerns.append("frame 0 carries no hook text, and TikTok shows it as the "
                            "preview -- give the first scene a headline")
        # Missing focus metadata is not evidence that captions clear the
        # source. Artifact pages can carry meaningful text to their bottom.
        band = declared.get("caption_band") or {}
        unknown = []
        for entry in (render_report or {}).get("geometry", []):
            content = entry.get("content")
            if (entry.get("type") in PROOF_TYPES and content
                    and not entry.get("focus_on_screen") and not entry.get("ink")
                    and content["y"] < band.get("bottom", 0)
                    and content["y"] + content["h"] > band.get("top", frame_h)):
                unknown.append(entry["scene"])
        if unknown:
            concerns.append("caption clearance unverified in: %s" % ", ".join(unknown))
    body = declared.get("min_body_text_px")
    if body is None:
        problems.append("the render drew no body text at all")
    elif body < MIN_BODY_TEXT_PX:
        problems.append(
            "smallest body text is %d px, under the %d px floor (%.1f px once "
            "the frame is %d px wide)"
            % (body, MIN_BODY_TEXT_PX, body * PREVIEW_WIDTH / 1080.0, PREVIEW_WIDTH)
        )
    fine = declared.get("min_fine_print_px")
    if fine is not None and fine < MIN_FINE_PRINT_PX:
        problems.append("the source label is %d px, under the %d px floor"
                        % (fine, MIN_FINE_PRINT_PX))
    over = declared.get("proof_over_caption_band") or []
    if over:
        problems.append("captions would sit on the proof in: %s" % ", ".join(over))
    ratio = declared.get("max_proof_area_ratio") or 0.0
    if measured is None:
        problems.append("the proof frame is a flat fill: nothing was drawn on it")
    elif ratio - measured["ink_area_ratio"] > MAX_DECLARED_GAP:
        problems.append(
            "the render report claims the proof fills %.0f%% of the frame but "
            "only %.0f%% of the stage band carries anything"
            % (100 * ratio, 100 * measured["ink_area_ratio"])
        )
    elif measured["ink_area_ratio"] < MIN_PROOF_INK_RATIO:
        concerns.append(
            "measured on the decoded frame, the proof's content spans %.0f%% "
            "of the picture (floor %.0f%%)"
            % (100 * measured["ink_area_ratio"], 100 * MIN_PROOF_INK_RATIO)
        )
    if ratio < MIN_PROOF_AREA_RATIO:
        concerns.append(
            "the biggest proof fills %.0f%% of the frame, under %.0f%% -- give "
            "the proof scene a focus rectangle so it fills the stage"
            % (100 * ratio, 100 * MIN_PROOF_AREA_RATIO)
        )

    if problems:
        report.add("legibility", FAIL, "; ".join(problems + concerns), data)
    elif concerns:
        report.add("legibility", REVIEW, "; ".join(concerns), data)
    else:
        report.add(
            "legibility", PASS,
            "body text >= %d px (%.0f px at %d wide), proof fills %.0f%% of the "
            "frame, %.0f%% measured on the decoded frame, captions clear of it"
            % (body, body * PREVIEW_WIDTH / 1080.0, PREVIEW_WIDTH,
               100 * ratio, 100 * measured["ink_area_ratio"]),
            data,
        )


def _check_on_screen_text(report: Report, plan_data: Optional[Dict]) -> None:
    """Accents on labels, and never the same sentence on screen twice."""
    if not plan_data:
        report.add("on_screen_text", REVIEW, "no edit-plan.json next to the video")
        return
    strings = []  # type: List[tuple]
    label = plan_data.get("source_label") or ""
    if label:
        strings.append(("source_label", label))
    for scene in plan_data.get("scenes", []):
        for field in ("label", "headline", "title", "subtitle", "caption"):
            value = scene.get(field) or ""
            if value.strip():
                strings.append(("%s.%s" % (scene.get("id", "?"), field), value))
        for index, panel in enumerate(scene.get("panels") or []):
            value = (panel.get("label") or "").strip()
            if value:
                strings.append(("%s.panels[%d].label" % (scene.get("id", "?"), index),
                                value))

    missing = []
    for field, value in strings:
        for written, expected in text_module.missing_accents(value):
            missing.append("%s: %r should be %r" % (field, written, expected))

    repeated = []
    for scene in plan_data.get("scenes", []):
        on_screen = [
            (field, scene.get(field) or "")
            for field in ("label", "headline", "title", "subtitle", "caption")
            if (scene.get(field) or "").strip()
        ]
        for index, panel in enumerate(scene.get("panels") or []):
            if (panel.get("label") or "").strip():
                on_screen.append(("panels[%d].label" % index, panel["label"]))
        for problem in text_module.duplicates(on_screen, scene.get("voice", "")):
            repeated.append("%s: %s" % (scene.get("id", "?"), problem))

    data = {"strings": len(strings), "missing_accents": missing,
            "repeated": repeated}
    if missing or repeated:
        report.add("on_screen_text", FAIL, "; ".join((missing + repeated)[:4]), data)
    else:
        report.add("on_screen_text", PASS,
                   "%d on-screen strings: accents intact, nothing said twice"
                   % len(strings), data)


def _check_keyword(report: Report, plan_data: Optional[Dict]) -> None:
    """The words somebody would search: heard, seen on the picture, and in each caption."""
    if not (plan_data or {}).get("keyword"):
        return
    places = platforms.keyword_places(plan_data, (plan_data.get("post") or {}).get("captions"))
    missing = [label for place, label in (
        ("voice", "the voice"), ("screen", "the picture"),
        ("caption", "every caption")) if not places[place]]
    data = {"keyword": plan_data["keyword"], "places": places}
    if missing:
        report.add("keyword", REVIEW, "%s is missing from %s" % (
            plan_data["keyword"], ", ".join(missing)), data)
    else:
        report.add("keyword", PASS, "%s is said, shown and in every caption"
                   % plan_data["keyword"], data)


def _check_deliverables(report: Report, out_dir: Path) -> None:
    from democut.render import DELIVERABLES

    missing = [
        name for name in DELIVERABLES
        if name != "qa.json" and not (out_dir / name).is_file()
    ]
    if missing:
        report.add("deliverables", FAIL, "missing: %s" % ", ".join(missing),
                   {"missing": missing})
    else:
        report.add("deliverables", PASS, "every P0 file is present")


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def _load_json(path: Path) -> Optional[Dict]:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None


def _check_speech(report: Report, target: Path, plan_data: Optional[Dict],
                  voice_available: Optional[bool]) -> None:
    """What a stranger hears, against what the script says.

    The final mix is transcribed -- voice, sounds, music and compression
    together -- by a model that is never shown the script.
    """
    name = "speech_intelligibility"
    scenes = [scene for scene in (plan_data or {}).get("scenes", []) if scene.get("voice")]
    if voice_available is False and scenes:
        report.add(name, REVIEW, "scripted narration is missing; intelligibility not verified")
        return
    if plan_data and not scenes:
        report.add(name, PASS, "no voice-over to listen to")
        return
    if not plan_data:
        report.add(name, REVIEW, "no edit-plan.json beside the video: no script to compare")
        return
    if not speech.available():
        report.add(name, REVIEW, "not verified: faster-whisper is not installed "
                                 "(python -m democut voices install whisper), so listen "
                                 "to the whole video once")
        return
    language = plan_data.get("language") or "fr"
    with tempfile.TemporaryDirectory() as folder:
        mix = Path(folder) / "mix.wav"
        try:
            ffmpeg.ffmpeg(["-i", str(target), "-vn", "-ac", "1", "-ar", "16000",
                           "-c:a", "pcm_s16le", str(mix)])
            heard = speech.transcribe([mix], language, folder)[0]
        except (ffmpeg.FFmpegError, venvs.VenvError, OSError) as exc:
            report.add(name, REVIEW, "not verified: %s" % exc)
            return
    transcript = " ".join(word["text"].strip() for word in heard)
    script = " ".join(scene["voice"] for scene in scenes)
    rate = speech.word_error_rate(script, transcript, language)
    said = [(scene["id"], word) for scene in scenes
            for word in speech.words_of(scene["voice"], language)]
    missed = {}  # type: Dict[str, List[str]]
    for index in speech.misheard([word for _, word in said],
                                 speech.words_of(transcript, language)):
        missed.setdefault(said[index][0], []).append(said[index][1])
    detail = "word error rate %.0f%% against the script (faster-whisper %s)" % (
        100 * rate, speech.model_name())
    if missed:
        detail += "; heard as something else: " + ", ".join(
            "%s (%s)" % (" ".join(words), scene) for scene, words in missed.items())
    report.add(name, REVIEW if rate > MAX_WORD_ERROR_RATE else PASS, detail,
               {"word_error_rate": round(rate, 4), "threshold": MAX_WORD_ERROR_RATE,
                "model": speech.model_name(), "transcript": transcript,
                "script": script, "missed": missed})


def run(target, out_dir=None, write: bool = True,
        export_frames: bool = True) -> Report:
    """Run every check against a rendered export."""
    target = Path(target)
    out_dir = Path(out_dir) if out_dir else target.parent
    report = Report(target)

    if not target.is_file():
        report.add("exists", FAIL, "no such file: %s" % target)
        return report

    try:
        info = ffmpeg.probe(target, exact_duration=True)
    except ffmpeg.FFmpegError as exc:
        report.add("probe", FAIL, "could not probe the export: %s" % exc)
        return report

    plan_data = _load_json(out_dir / "edit-plan.json")
    render_report = _load_json(out_dir / "render-report.json")
    voice_available = None
    if render_report:
        voice_available = render_report.get("voice", {}).get("available")
    elif plan_data:
        voice_available = (
            plan_data.get("rendered_with", {}).get("voice", {}).get("available")
        )

    # Listening is most of the time a check takes, and needs nothing from the others.
    heard = Report(target)
    aside = futures.ThreadPoolExecutor(1)
    listening = aside.submit(activity.lent(_check_speech), heard, target, plan_data,
                             voice_available)
    aside.shutdown(wait=False)

    _check_streams(report, info)
    _check_decode(report, target, info)
    _check_duration(report, info, plan_data)
    _check_faststart(report, target)
    _check_audio(report, target, voice_available)
    duration = info.duration or 0.0
    proof_time = _proof_window(plan_data, duration)
    _check_captions(report, out_dir / "captions.srt", duration)
    _check_editorial(report, plan_data)
    _check_on_screen_text(report, plan_data)
    _check_keyword(report, plan_data)
    _check_frames(report, target, duration, plan_data,
                  (out_dir / "qa-frames") if export_frames else None,
                  proof_time=proof_time)
    _check_legibility(report, target, render_report, proof_time)
    _check_rhythm(report, render_report)
    _check_layout(report, render_report)
    _check_masks(report, target, render_report)
    _check_cover(report, out_dir / "cover.png", render_report)
    listening.result()
    report.checks += heard.checks
    _check_deliverables(report, out_dir)

    if voice_available is False:
        report.add("voice", REVIEW,
                   "rendered without a speech engine: captions are timed by a "
                   "reading-speed estimate, not by real audio")

    elif render_report:
        voice = render_report.get("voice", {})
        spoken = voice.get("spoken_blocks")
        total = voice.get("total_blocks")
        if spoken is not None and total is not None and spoken < total:
            report.add("voice", REVIEW,
                       "%d of %d narration blocks were spoken; remaining captions "
                       "use estimated timings" % (spoken, total))

    if write:
        plat.write_text(
            out_dir / "qa.json",
            json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
        )
    return report
