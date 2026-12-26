"""The virtual camera over a capture: where it looks, and how it gets there.

A pose is ``{scale, x, y}``: the media layer scaled about the window's centre,
then translated. The track is sampled here, one keyframe per frame, and
interpolated linearly by Remotion -- which is what lets QA re-derive a privacy
mask's position on a decoded frame while the picture moves.

The camera itself is a damped spring chasing a list of shots. Each shot is a
hard change of target, so the move starts fast and lands with a hint of
overshoot; between shots it keeps creeping, because a held frame looks broken.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence, Tuple

Pose = Dict[str, float]

# Stiff enough to land in a third of a second, damped enough (ratio 0.8) that
# the overshoot reads as weight and not as wobble.
STIFFNESS = 220.0
DAMPING = 24.0
SUBSTEPS = 4

# How fast a held shot keeps moving in, per second, and how far at most.
CREEP = 0.012
MAX_CREEP = 0.032

# A pan from one part of a wide recording to another takes most of a second.
PAN = 0.42
PAN_SECONDS = 0.8


def cover_losses(content_w: int, content_h: int,
                 crop: Dict[str, int]) -> Tuple[float, float]:
    """Share of a source's width and height lost to filling the window."""
    crop_w, crop_h = max(1, int(crop["w"])), max(1, int(crop["h"]))
    scale = max(content_w / float(crop_w), content_h / float(crop_h))
    return (max(0.0, 1.0 - (content_w / scale) / crop_w),
            max(0.0, 1.0 - (content_h / scale) / crop_h))


def media_layout(content_w: int, content_h: int, crop: Dict[str, int],
                 fit: str, scale: Optional[float] = None) -> Dict:
    """Place a cropped source inside a window's content box.

    ``cover`` fills the box and lets the overflow be clipped -- that is what
    makes the proof dominate. ``contain`` shows the whole frame, which is the
    only honest way to show "the rush as it was handed over".
    """
    crop_w = max(1, int(crop["w"]))
    crop_h = max(1, int(crop["h"]))
    if scale is None:
        pick = min if fit == "contain" else max
        scale = pick(content_w / float(crop_w), content_h / float(crop_h))
    width = crop_w * scale
    height = crop_h * scale
    return {
        "scale": scale,
        "width": width,
        "height": height,
        "offset_x": (content_w - width) / 2.0,
        "offset_y": (content_h - height) / 2.0,
    }


def _clamp_translate(value: float, span: float, media_origin: float,
                     media_span: float, scale: float, cover: bool,
                     inset: float = 0.0) -> float:
    """Keep a covered media layer covering the box after a pose transform.

    ``inset`` lets the top edge come down by that much: the strip it frees is
    where the timecode sits, so a source's first line is never under it.
    """
    if not cover:
        return value
    centre = span / 2.0
    low = span - centre - (media_origin + media_span - centre) * scale
    high = inset - centre - (media_origin - centre) * scale
    if low > high:
        return 0.0
    return max(low, min(high, value))


def pose_for(content_w: int, content_h: int, layout: Dict,
             focus_media: Optional[Dict[str, float]], band: Tuple[float, float],
             scale: float, cover: bool, inset: float = 0.0) -> Pose:
    """The translation that puts ``focus_media`` in ``band`` at ``scale``."""
    if focus_media is None:
        return {"scale": scale, "x": 0.0, "y": 0.0}
    centre_x, centre_y = content_w / 2.0, content_h / 2.0
    focus_cx = focus_media["x"] + focus_media["w"] / 2.0
    focus_cy = focus_media["y"] + focus_media["h"] / 2.0
    translate_x = -(focus_cx - centre_x) * scale
    translate_y = (band[0] + band[1]) / 2.0 - centre_y - (focus_cy - centre_y) * scale
    return {
        "scale": scale,
        "x": _clamp_translate(translate_x, content_w, layout["offset_x"],
                              layout["width"], scale, cover),
        "y": _clamp_translate(translate_y, content_h, layout["offset_y"],
                              layout["height"], scale, cover, inset),
    }


class Shot(object):
    """From ``at`` (a scene-local frame) on, the camera wants to be here.

    ``pace`` under 1 slows the way there: a pan across a screen, not a punch.
    """

    def __init__(self, at: int, scale: float, x: float = 0.0, y: float = 0.0,
                 creep: float = CREEP, pace: float = 1.0):
        self.at, self.scale, self.x, self.y, self.creep = int(at), scale, x, y, creep
        self.pace = pace


def film(shots: Sequence[Shot], frames: int, hold: int, fps: int,
         project: Callable[[float, float, float], Pose]) -> List[Pose]:
    """Chase the shots with a spring; one keyframe per frame.

    ``project`` turns the camera state into a pose, clamped to the source. The
    first ``hold`` frames repeat the first pose exactly.
    """
    frames = max(2, int(frames))
    shots = sorted(shots, key=lambda shot: shot.at)
    state = [shots[0].scale, shots[0].x, shots[0].y]
    speed = [0.0, 0.0, 0.0]
    step = 1.0 / (fps * SUBSTEPS)
    poses = []  # type: List[Pose]
    for frame in range(frames):
        pose = project(*state)
        poses.append({"at": frame, "scale": round(pose["scale"], 6),
                      "x": round(pose["x"], 3), "y": round(pose["y"], 3)})
        if frame < hold:
            continue
        shot = shots[0]
        for candidate in shots:
            if candidate.at <= frame:
                shot = candidate
        since = (frame - max(shot.at, hold)) / float(fps)
        stiffness, damping = STIFFNESS * shot.pace ** 2, DAMPING * shot.pace
        target = (shot.scale * (1.0 + min(MAX_CREEP, shot.creep * since)), shot.x, shot.y)
        for _ in range(SUBSTEPS):
            for axis in range(3):
                pull = stiffness * (target[axis] - state[axis]) - damping * speed[axis]
                speed[axis] += pull * step
                state[axis] += speed[axis] * step
    return poses


def pose_at(poses: Sequence[Pose], frame: float) -> Pose:
    """Read the pose track back, with the same linear rule Remotion uses."""
    if not poses:
        return {"scale": 1.0, "x": 0.0, "y": 0.0}
    if frame <= poses[0]["at"]:
        return dict(poses[0])
    for left, right in zip(poses, poses[1:]):
        if frame <= right["at"]:
            ratio = (frame - left["at"]) / (float(right["at"] - left["at"]) or 1.0)
            return {key: left[key] + (right[key] - left[key]) * ratio
                    for key in ("scale", "x", "y")}
    return dict(poses[-1])


def on_screen(rect: Dict[str, float], pose: Pose, content_w: int, content_h: int,
              origin: Tuple[int, int]) -> Dict[str, float]:
    """Where a media-layer rectangle lands in the frame under a pose."""
    centre_x, centre_y = content_w / 2.0, content_h / 2.0
    return {
        "x": origin[0] + centre_x + (rect["x"] - centre_x) * pose["scale"] + pose["x"],
        "y": origin[1] + centre_y + (rect["y"] - centre_y) * pose["scale"] + pose["y"],
        "w": rect["w"] * pose["scale"],
        "h": rect["h"] * pose["scale"],
    }
