"""Rendering: an ``edit-plan.json`` in, a postable vertical MP4 out.

Shape of the pipeline
---------------------
1. synthesise and **measure** the voice-over, then lay the timeline on it;
2. render one silent 1080x1920 segment per scene;
3. assemble the voice track with real silence between blocks and normalise it;
4. one final pass: concatenate the segments, burn the subtitles with libass,
   mux the audio, write a faststart MP4.

Two invariants keep this portable and safe:

* FFmpeg always runs with ``cwd`` set to the work directory, and every path
  that ends up *inside* a filter string is a short relative ASCII one
  (``fonts/Barlow-Bold.ttf``, ``captions.ass``). Source media is passed as a
  plain argument, where no escaping grammar applies at all. The escaping
  helpers are still used on those relative paths, as a tested safety net.
* On-screen text is never interpolated into a filter string: it goes to a
  UTF-8 file read by ``drawtext``'s ``textfile=`` with ``expansion=none``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from democut import activity, assets, attention, brand as brand_module, cache as cache_module
from democut import camera
from democut import captions, endcard, episode, presets
from democut import escaping as esc
from democut import ffmpeg, fontmetrics, post
from democut import platform_support as plat
from democut import style as style_module
from democut import voice as voice_module
from democut.terminal_type import wrap_command
from democut.plan import (MAX_HOOK_END, EditPlan, Scene, measure_duration, place_voices,
                          resolve_timeline)

# Files the P0 deliverable must contain (BRIEF.md 5).
DELIVERABLES = (
    "final.mp4",
    "cover.png",
    "captions.srt",
    "edit-plan.json",
    "post.md",
    "contact-sheet.jpg",
    "qa.json",
)


class RenderError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def hex_to_ffmpeg(colour: str, alpha: Optional[float] = None) -> str:
    """``#RRGGBB`` -> ``0xRRGGBB`` (FFmpeg's colour syntax), with optional alpha."""
    value = "0x" + colour.lstrip("#").upper()
    return "%s@%.3f" % (value, alpha) if alpha is not None else value


def estimate_max_chars(width: int, font_size: int, factor: float = 0.52) -> int:
    """How many characters of Barlow fit in ``width`` pixels at this size.

    An approximation: FFmpeg gives no way to measure a string before drawing
    it, and pulling in a font library would break the stdlib-only rule. The
    factor was checked against rendered frames.
    """
    return max(8, int(width / max(1.0, font_size * factor)))


class TextPool(object):
    """Writes on-screen strings to UTF-8 files for ``drawtext``'s ``textfile=``."""

    def __init__(self, work_dir: Path):
        self.dir = Path(work_dir) / "text"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._count = 0

    def add(self, text: str) -> str:
        self._count += 1
        name = "t%03d.txt" % self._count
        plat.write_text(self.dir / name, text)
        return "text/" + name


def drawtext(
    pool: TextPool,
    text: str,
    font: str,
    size: int,
    colour: str,
    x: str,
    y: str,
    enable: Optional[str] = None,
    line_spacing: Optional[int] = None,
) -> str:
    """Build one ``drawtext`` filter. ``text`` never enters the filter string."""
    options = [
        "fontfile=" + esc.filter_path(font),
        "textfile=" + esc.filter_path(pool.add(text)),
        "expansion=none",
        "fontcolor=" + colour,
        "fontsize=%d" % size,
        "x=" + esc.filter_option(str(x)),
        "y=" + esc.filter_option(str(y)),
    ]
    if line_spacing is not None:
        options.append("line_spacing=%d" % line_spacing)
    if enable:
        options.append("enable=" + esc.filter_option(enable))
    return "drawtext=" + ":".join(options)


def drawbox(x: int, y: int, w: int, h: int, colour: str, thickness=None) -> str:
    """Filled rectangle, or an outline when ``thickness`` is given."""
    return "drawbox=x=%d:y=%d:w=%d:h=%d:color=%s:t=%s" % (
        x, y, w, h, colour, "fill" if thickness is None else str(thickness)
    )


# --------------------------------------------------------------------------
# Render context
# --------------------------------------------------------------------------

def unsupported_features(plan: EditPlan, look: Optional[Dict]) -> List[str]:
    """What the plan asks for and only the motion engine can draw.

    ``look`` is ``preset["look"]``: None for the house look, which has no printed stage here.
    """
    return ["scene %s: %s need the motion engine; the ffmpeg engine renders "
            "without them" % (scene.id, what)
            for scene in plan.scenes
            for what in (["its stickers and counters"] if not look and any(
                item.kind in ("sticker", "counter") for item in scene.overlays) else [])
            + (["its emoji, logos and web pictures"] if any(
                item.kind not in ("sticker", "counter") for item in scene.overlays) else [])
            + (["its accent words"] if scene.accent and not look else [])] + (
        ["the music bed needs the motion engine; the ffmpeg engine renders without it"]
        if getattr(plan, "music", None) else [])


class Context(object):
    def __init__(self, plan: EditPlan, work: Path, preset: Dict):
        self.plan = plan
        self.work = Path(work)
        self.preset = preset
        self.width = int(preset["output"]["width"])
        self.height = int(preset["output"]["height"])
        self.fps = int(preset["output"]["fps"])
        # This engine draws the accent as rules and type only: no large area.
        self.colours = dict(preset["colours"], **style_module.accent_roles(preset["colours"]))
        self.layout = preset["layout"]
        # A look's flat version: its alignment and title. None for the house.
        self.look = preset.get("look")
        self.flat = self.look["flat"] if self.look else None
        self.mono = self.look["faces"]["mono"] if self.look else "mono"
        if self.flat:
            self.layout = dict(self.layout, title_size=self.flat["title_size"])
        self.pool = TextPool(self.work)
        self.fonts_dir = assets.stage_fonts(
            self.work, preset.get("look", {}).get("faces", {}).values())
        # The style's title face; without one this engine keeps to Barlow.
        self.title_font = preset.get("type", {}).get("title", "sans_bold")
        self.geometry = []  # type: List[Dict]
        # Every string burned into the picture, with the size it was drawn at.
        # QA reads this back to judge legibility on a phone (see qa.py).
        self.text_metrics = []  # type: List[Dict]
        # What a look prints under and over the scenes. The house look has none.
        self.printer = None
        if self.look:
            from democut import flatstage   # it measures with ``stage``, which imports us
            self.printer = flatstage.FlatStage(preset, plan, self.work, self.text_metrics)

    def font(self, role: str) -> str:
        return self.fonts_dir + "/" + assets.font_file(role)

    def colour(self, name: str, alpha: Optional[float] = None) -> str:
        return hex_to_ffmpeg(self.colours[name], alpha)

    def cased(self, text: str) -> str:
        return text.upper() if self.look and self.look["upper"] else text

    def left(self) -> bool:
        return bool(self.flat) and self.flat["align"] == "left"

    def set_title(self, text: str, width: int, size: int,
                  max_lines: int) -> Tuple[List[str], int]:
        """Lines and size of a title. Bricolage is wider than Barlow, so a
        face the style chose is measured instead of estimated."""
        text = self.cased(text)
        if self.title_font == "sans_bold":
            return captions.wrap(text, estimate_max_chars(width, size), max_lines), size
        while True:
            average = fontmetrics.text_width(text, self.title_font, size) / max(1, len(text))
            lines = captions.wrap(text, max(8, int(width / average)), max_lines)
            if size <= MIN_TITLE_SIZE or all(
                    fontmetrics.text_width(line, self.title_font, size) <= width
                    for line in lines):
                return lines, size
            size -= 2

    def stage(self, scene: Optional[Scene] = None) -> Dict[str, int]:
        """The area a proof scene gets to fill.

        A scene with no headline reclaims the band the headline would have
        used: there is no reason to hold empty frame above a terminal.
        """
        region = dict(self.layout["stage"])
        if scene is None or not getattr(scene, "headline", "").strip():
            top = int(self.layout["stage_top_bare"])
            return {"x": region["x"], "y": top, "w": region["w"],
                    "h": region["y"] + region["h"] - top}
        return region

    def draw(self, scene_id: str, role: str, text: str, font_role: str,
             size: int, colour: str, x, y, **kwargs) -> str:
        """``drawtext`` plus a record of what was drawn and how big."""
        size = int(size)
        self.text_metrics.append(
            {"scene": scene_id, "role": role, "size_px": size,
             "characters": len(text)}
        )
        return drawtext(self.pool, text, self.font(font_role), size, colour,
                        x, y, **kwargs)


# Roles that carry meaning and must stay readable on a phone. The source
# label is deliberately not in here: it is a disclosure stamp, judged against
# its own, smaller floor, and QA reports it separately rather than hiding it.
BODY_ROLES = ("label", "headline", "title", "subtitle", "terminal", "caption",
              "panel_label", "sticker", "counter", "strip")
FINE_PRINT_ROLES = ("source_label", "timecode", "edge", "episode")
MIN_TITLE_SIZE = 48


def _badge_filters(ctx: Context, scene: Scene) -> List[str]:
    """The 'synthetic demo' stamp, drawn on every scene when the plan asks."""
    label = ctx.plan.source_label.strip()
    if not label:
        return []
    layout = ctx.layout
    size = int(layout["badge_size"])
    width = int(len(label) * size * 0.56) + 44
    x = (ctx.width - width) // 2
    y = int(layout["badge_y"])
    return [
        drawbox(x, y - 12, width, size + 26, ctx.colour("surface")),
        ctx.draw(scene.id, "source_label", label, "sans", size,
                 ctx.colour("muted"), "(w-text_w)/2", str(y)),
    ]


def _label_filters(ctx: Context, scene: Scene) -> List[str]:
    """The small chip naming the current beat (problem / action / proof), and the
    number of the episode across from it."""
    layout = ctx.layout
    size = int(layout["label_size"])
    y = int(layout["label_y"])
    side = int(layout["safe_side"])
    number = episode.mark(ctx.plan)
    across = [ctx.draw(scene.id, "episode", number, "sans_bold", size, ctx.colour("text"),
                       "w-%d-text_w" % side, str(y))] if number else []
    if not scene.label.strip():
        return across
    return across + [
        drawbox(side, y - 10, 8, size + 20, ctx.colour("accent_text")),
        ctx.draw(scene.id, "label", scene.label.upper(), "sans_bold", size,
                 ctx.colour("text"), str(side + 28), str(y)),
    ]


def _headline_filters(ctx: Context, scene: Scene) -> List[str]:
    """The one short line a proof scene may carry, above the stage."""
    if not scene.headline.strip():
        return []
    layout = ctx.layout
    usable = ctx.width - 2 * int(layout["safe_side"])
    lines, size = ctx.set_title(scene.headline, usable, int(layout["headline_size"]), 2)
    line_height = size + int(layout["headline_line_spacing"])
    top = int(layout["headline_y"]) - (len(lines) - 1) * line_height
    return [
        ctx.draw(scene.id, "headline", line, ctx.title_font, size,
                 ctx.colour("text"), "(w-text_w)/2", str(top + index * line_height))
        for index, line in enumerate(lines)
    ]


def _title_filters(ctx: Context, scene: Scene) -> List[str]:
    layout = ctx.layout
    usable = ctx.width - 2 * int(layout["safe_side"])
    lines, title_size = ctx.set_title(scene.title, usable, int(layout["title_size"]), 4)
    line_height = title_size + int(layout["title_line_spacing"])
    top = int(layout["title_y"]) - (len(lines) - 1) * line_height // 2
    filters = [
        drawbox(
            (ctx.width - 120) // 2, top - 70, 120, 6, ctx.colour("accent_text")
        )
    ]
    for index, line in enumerate(lines):
        filters.append(
            ctx.draw(scene.id, "title", line, ctx.title_font, title_size,
                     ctx.colour("text"), "(w-text_w)/2",
                     str(top + index * line_height))
        )
    if scene.subtitle.strip():
        subtitle_size = int(layout["subtitle_size"])
        subtitle_lines = captions.wrap(
            scene.subtitle, estimate_max_chars(usable, subtitle_size), max_lines=3
        )
        base = top + len(lines) * line_height + int(layout["subtitle_gap"])
        for index, line in enumerate(subtitle_lines):
            filters.append(
                ctx.draw(scene.id, "subtitle", line, "sans", subtitle_size,
                         ctx.colour("muted"), "(w-text_w)/2",
                         str(base + index * (subtitle_size + 10)))
            )
    return filters


def _card_filters(ctx: Context, fill: str, card: Dict[str, int]) -> List[str]:
    filters = [drawbox(card["x"], card["y"], card["w"], card["h"], fill)]
    # A look has its frame printed around the card, under it: a mask at its edge stays whole.
    return filters if ctx.printer else filters + [
        drawbox(card["x"], card["y"], card["w"], card["h"], ctx.colour("border"),
                int(ctx.layout["card_border"]))]


def _chrome_filters(ctx: Context, card: Dict[str, int], chrome: int) -> List[str]:
    """The window bar at the top of a card: three dots, nothing else."""
    filters = [drawbox(card["x"], card["y"], card["w"], chrome, ctx.colour("surface"))]
    for index in range(3):
        filters.append(
            drawbox(card["x"] + 28 + index * 28, card["y"] + chrome // 2 - 6, 12, 12,
                    ctx.colour("muted"))
        )
    return filters


# --------------------------------------------------------------------------
# Per-scene segments
# --------------------------------------------------------------------------

SEGMENT_ENCODE = [
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
    "-pix_fmt", "yuv420p", "-an",
]


def _background_input(ctx: Context, scene: Scene, *cards, **more) -> List[str]:
    """The ground of a scene, with all a look prints on it: its art, its titles."""
    if ctx.printer:
        return ["-loop", "1", "-framerate", str(ctx.fps), "-t", "%.3f" % scene.duration,
                "-i", ctx.printer.ground(scene, cards, **more)]
    return ["-f", "lavfi", "-i", "color=c=%s:s=%dx%d:r=%d:d=%.3f" % (
        hex_to_ffmpeg(ctx.colours["background"]), ctx.width, ctx.height, ctx.fps,
        scene.duration)]


def _type_filters(ctx: Context, scene: Scene) -> List[str]:
    """The headline and the small print of a proof scene."""
    return [] if ctx.printer else (_headline_filters(ctx, scene) + _label_filters(ctx, scene)
                                   + _badge_filters(ctx, scene))


def _finish_segment_args(ctx: Context, scene: Scene, args: List[str]) -> List[str]:
    """Append the shared encode flags; the caller still owes the output name."""
    args = args + ["-t", "%.3f" % scene.duration, "-r", str(ctx.fps)] + SEGMENT_ENCODE
    return args + ffmpeg.cfr_flag()


def _printed_title(ctx: Context, scene: Scene) -> List[str]:
    """A title or an end card in a look: one picture, and the logo on it."""
    printer, card = ctx.printer, endcard.of(ctx.plan)
    signed = scene.type == "cta" and card["signature"] == "brand" and card["logo"]
    if not signed:
        args = _background_input(ctx, scene) + ["-vf", "format=yuv420p"]
    else:
        side, top = int(ctx.layout["safe_side"]), 300
        facts = endcard.logo_facts(card["logo"])
        box = endcard.fitted(facts, (ctx.width - 2 * side) * 0.7, 260)
        w, h, pad = int(box["w"]), int(box["h"]), int(box["pad"])
        left = side if ctx.left() else (ctx.width - w) // 2
        plate = [drawbox(left, top, w, h, hex_to_ffmpeg(facts["plate"]))] if facts["plate"] else []
        graph = "[0:v]%s[card];[1:v]scale=%d:%d,format=rgba[logo];[card][logo]overlay=%d:%d[v]" % (
            ",".join(plate) or "null", w - 2 * pad, h - 2 * pad, left + pad, top + pad)
        logo = {"x": left, "y": top, "w": w, "h": h}
        args = _background_input(ctx, scene, logo=logo) + [
            "-i", card["logo"], "-filter_complex", graph, "-map", "[v]"]
    blocked = printer.blocks(scene, "title", "command", "art")
    if signed:
        blocked.append((logo, 20.0, 0.0))
    printer.stick(scene, {"x": 40, "y": 300, "w": 1000, "h": 1090}, blocked)
    return _finish_segment_args(ctx, scene, args)


def _render_title(ctx: Context, scene: Scene) -> List[str]:
    if ctx.printer:
        return _printed_title(ctx, scene)
    chain = (_title_filters(ctx, scene) + _label_filters(ctx, scene)
             + _badge_filters(ctx, scene))
    args = _background_input(ctx, scene)
    card = endcard.of(ctx.plan)
    if scene.type != "cta" or card["signature"] != "brand":
        return _finish_segment_args(ctx, scene, args + ["-vf", ",".join(chain)])
    # Under the headline's line, above the title: the one place always free.
    side, top = int(ctx.layout["safe_side"]), 300
    ink = ctx.colour("text")
    if endcard.link(ctx.plan):      # just above the captions, where the title ends at the latest
        chain.append(ctx.draw(scene.id, "link", endcard.link(ctx.plan), ctx.title_font, 48, ink,
                              "(w-text_w)/2", "1340"))
    if not card["logo"]:
        chain.append(ctx.draw(scene.id, "mark", card["name"], ctx.title_font,
                              min(72, int((ctx.width - 2 * side) / (len(card["name"]) * 0.56))),
                              ink, "(w-text_w)/2", str(top)))
        return _finish_segment_args(ctx, scene, args + ["-vf", ",".join(chain)])
    facts = endcard.logo_facts(card["logo"])
    box = endcard.fitted(facts, (ctx.width - 2 * side) * 0.7, 260)
    left = int(ctx.width - box["w"]) // 2
    if facts["plate"]:
        chain.append(drawbox(left, top, int(box["w"]), int(box["h"]),
                             hex_to_ffmpeg(facts["plate"])))
    pad = int(box["pad"])
    graph = "[0:v]%s[card];[1:v]scale=%d:%d,format=rgba[logo];[card][logo]overlay=%d:%d[v]" % (
        ",".join(chain), int(box["w"]) - 2 * pad, int(box["h"]) - 2 * pad, left + pad, top + pad)
    return _finish_segment_args(ctx, scene, args + ["-i", card["logo"], "-filter_complex", graph,
                                                    "-map", "[v]"])


def _even(value) -> int:
    """Round to an even number: yuv420p chroma is subsampled 2:1."""
    return int(round(value / 2.0)) * 2


def fill_region(region: Dict[str, int], source_w: int, source_h: int,
                focus: Optional[Dict[str, int]] = None, padding: int = 14,
                fit: str = "fill") -> Dict:
    """Decide the crop window and the card for a clip inside ``region``.

    ``focus`` is the rectangle that *must* stay fully visible, in source
    pixels; it defaults to the whole frame, which reproduces the old
    letterboxed ``contain`` behaviour exactly. The clip is scaled so the focus
    is as large as the region allows, and the crop window is then grown around
    it -- never into it -- until it uses the region in both directions. That
    is what stops a wide app capture from sitting in a small strip of black.

    ``fit="contain"`` keeps the whole source frame visible instead; it exists
    so a ``split`` scene can show "the rush as it was handed over".
    """
    available_w = max(2, region["w"] - 2 * padding)
    available_h = max(2, region["h"] - 2 * padding)
    if source_w <= 0 or source_h <= 0:
        source_w, source_h = max(1, source_w), max(1, source_h)
    if fit == "contain" or not focus:
        focus = {"x": 0, "y": 0, "w": source_w, "h": source_h}
    focus_w = max(1, min(int(focus["w"]), source_w))
    focus_h = max(1, min(int(focus["h"]), source_h))

    # The focus must fit: the smaller of the two scales wins.
    scale = min(available_w / float(focus_w), available_h / float(focus_h))
    # ...then grow the window around it to spend the rest of the region.
    # Never below the focus itself: integer truncation must not shave a pixel
    # off the very rectangle this is meant to keep whole.
    crop_w = max(focus_w, int(min(source_w, available_w / scale)))
    crop_h = max(focus_h, int(min(source_h, available_h / scale)))
    centre_x = int(focus["x"]) + focus_w / 2.0
    centre_y = int(focus["y"]) + focus_h / 2.0
    crop_x = int(round(min(max(0.0, centre_x - crop_w / 2.0), source_w - crop_w)))
    crop_y = int(round(min(max(0.0, centre_y - crop_h / 2.0), source_h - crop_h)))

    clip_w = max(2, _even(crop_w * scale))
    clip_h = max(2, _even(crop_h * scale))
    card = {"w": clip_w + 2 * padding, "h": clip_h + 2 * padding}
    card["x"] = _even(region["x"] + (region["w"] - card["w"]) / 2.0)
    card["y"] = _even(region["y"] + (region["h"] - card["h"]) / 2.0)
    return {
        "card": card,
        "clip": {"w": clip_w, "h": clip_h,
                 "x": card["x"] + padding, "y": card["y"] + padding},
        "crop": {"x": crop_x, "y": crop_y, "w": crop_w, "h": crop_h},
        "scale": clip_w / float(crop_w),
    }


def _push_in_filters(ctx: Context, scene: Scene, width: int, height: int,
                     frames: int) -> List[str]:
    """A slow push-in towards the centre, or nothing at all.

    Disabled on any scene carrying a privacy mask: the mask would drift with
    the zoom and QA's pixel check of it must stay exact arithmetic, not an
    approximation.
    """
    push = scene.push_in
    if push is None:
        push = float(ctx.layout.get("push_in", 0.0))
    if scene.masks:
        push = 0.0
    if push <= 0.0 or frames < 2:
        return []
    # zoompan samples its input, so hand it more pixels than it will keep.
    return [
        "scale=%d:%d:flags=bicubic" % (_even(width * 2), _even(height * 2)),
        "zoompan=z=" + esc.filter_option(
            "min(1+%.5f*on/%d,%.5f)" % (push / float(frames - 1), frames - 1, 1.0 + push)
        )
        + ":x=" + esc.filter_option("iw/2-(iw/zoom/2)")
        + ":y=" + esc.filter_option("ih/2-(ih/zoom/2)")
        + ":d=1:s=%dx%d:fps=%d" % (width, height, ctx.fps),
    ]


# A source that loses more than this to filling the card is another shape: DemoCut then
# looks for the part worth showing (see ``attention``).
MAX_LOST_WIDTH, MAX_LOST_HEIGHT = 0.12, 0.32


def _followed(scene: Scene, region: Dict[str, int], padding: int, crop: Dict[str, int],
              duration: float) -> List[attention.Stop]:
    """What to show of a wide recording when the plan names no part of it.

    One size for all the stops: a filter graph pans, it does not zoom.
    """
    wide, high = region["w"] - 2 * padding, region["h"] - 2 * padding
    lost_w, lost_h = camera.cover_losses(wide, high, crop)
    if scene.focus or scene.zoom or scene.fit == "whole" or (
            lost_w <= MAX_LOST_WIDTH and lost_h <= MAX_LOST_HEIGHT):
        return []
    stops = attention.follow(scene.source, scene.start, duration, crop, wide / float(high),
                             1.0 - lost_w, [(m.x, m.y, m.w, m.h) for m in scene.masks],
                             [(click.at, click.x, click.y) for click in scene.clicks])
    if not stops:
        return []
    if scene.masks:         # QA reads a mask back where it was, so nothing moves
        ends = [stop.at for stop in stops[1:]] + [duration]
        stops = [max(zip(stops, ends), key=lambda pair: pair[1] - pair[0].at)[0]._replace(at=0.0)]
    w, h = max(stop.w for stop in stops), max(stop.h for stop in stops)
    return [stop._replace(
        x=min(max(crop["x"], stop.x - (w - stop.w) // 2), crop["x"] + crop["w"] - w),
        y=min(max(crop["y"], stop.y - (h - stop.h) // 2), crop["y"] + crop["h"] - h),
        w=w, h=h) for stop in stops]


def _pan(stops: Sequence[attention.Stop], axis: str, room: int) -> str:
    """Where the crop is at ``t``, easing from one stop to the next."""
    places = [min(max(0, getattr(stop, axis)), room) for stop in stops]
    moves = ["%d" % places[0]]
    for stop, before, after in zip(stops[1:], places, places[1:]):
        if after != before:
            way = "clip((t-%.3f)/%.2f,0,1)" % (stop.at, camera.PAN_SECONDS)
            moves.append("(%d)*%s*%s*(3-2*%s)" % (after - before, way, way, way))
    return "+".join(moves)


def _push_in_amount(ctx: Context, scene: Scene) -> float:
    push = scene.push_in
    if push is None:
        push = float(ctx.layout.get("push_in", 0.0))
    return 0.0 if scene.masks else float(push)


def _render_capture(ctx: Context, scene: Scene) -> List[str]:
    region = ctx.stage(scene)
    padding = int(ctx.layout["card_padding"])
    source_size = ffmpeg.probe(scene.source).display_size() or (16, 9)
    if scene.zoom:
        visible_w = max(1, min(scene.zoom.w, source_size[0] - scene.zoom.x))
        visible_h = max(1, min(scene.zoom.h, source_size[1] - scene.zoom.y))
    else:
        visible_w, visible_h = source_size
    source_length = max(0.0, scene.end - scene.start)
    take = min(source_length, scene.duration) if source_length else scene.duration
    stops = _followed(scene, region, padding, {
        "x": 0, "y": 0, "w": visible_w, "h": visible_h}, take)
    focus = scene.focus.to_dict() if scene.focus else None
    if stops:
        focus = {key: getattr(stops[0], key) for key in "xywh"}
    layoutable = fill_region(region, visible_w, visible_h, focus, padding,
                             "fill" if focus else scene.fit)
    card = layoutable["card"]
    clip_box = layoutable["clip"]
    crop = layoutable["crop"]
    inner_w, inner_h = clip_box["w"], clip_box["h"]

    clip = []  # type: List[str]
    # Masks come first: their coordinates are source pixels, as read off the
    # contact sheet, so they must be applied before any crop or scale.
    for mask in scene.masks:
        clip.append(
            "drawbox=x=%d:y=%d:w=%d:h=%d:color=%s:t=fill"
            % (mask.x, mask.y, mask.w, mask.h, ctx.colour("mask"))
        )
    if scene.zoom:
        clip.append(
            "crop=%d:%d:%d:%d" % (scene.zoom.w, scene.zoom.h, scene.zoom.x, scene.zoom.y)
        )
    if len(stops) > 1:
        clip.append("crop=%d:%d:x=%s:y=%s" % (
            crop["w"], crop["h"],
            esc.filter_option(_pan(stops, "x", visible_w - crop["w"])),
            esc.filter_option(_pan(stops, "y", visible_h - crop["h"]))))
    elif (crop["w"], crop["h"]) != (visible_w, visible_h) or crop["x"] or crop["y"]:
        clip.append("crop=%d:%d:%d:%d" % (crop["w"], crop["h"], crop["x"], crop["y"]))
    # Exact size: the aspect ratio was preserved when computing it, so FFmpeg
    # does not get to round it differently from the card.
    clip.append("scale=%d:%d:flags=lanczos" % (inner_w, inner_h))
    clip.append("setsar=1")
    clip.append("fps=%d" % ctx.fps)
    hold = scene.duration - take
    if hold > 1.0 / ctx.fps:
        # The chosen range is shorter than the scene: freeze the last frame
        # rather than speeding the demo up or looping it.
        clip.append("tpad=stop_mode=clone:stop_duration=%.3f" % hold)
    frames = int(round(scene.duration * ctx.fps))
    clip += _push_in_filters(ctx, scene, inner_w, inner_h, frames)

    graph = [
        "[1:v]" + ",".join(clip) + "[clip]",
        "[0:v]" + ",".join(_card_filters(ctx, ctx.colour("surface"), card)) + "[bg]",
        "[bg][clip]overlay=x=%d:y=%d:eof_action=repeat[withclip]"
        % (clip_box["x"], clip_box["y"]),
    ]
    tail = _type_filters(ctx, scene)
    if tail:
        graph.append("[withclip]" + ",".join(tail) + "[out]")
        final_label = "[out]"
    else:
        final_label = "[withclip]"

    args = _background_input(ctx, scene, card)
    if ctx.printer:
        _stick_beside(ctx, scene, clip_box, crop, layoutable["scale"])
    args += ["-ss", "%.3f" % scene.start, "-t", "%.3f" % take, "-i", str(scene.source)]
    args += ["-filter_complex", ";".join(graph), "-map", final_label]

    ctx.geometry.append(
        {
            "scene": scene.id,
            "type": "capture",
            "start_time": round(scene.start_time, 3),
            "duration": round(scene.duration, 3),
            "card": card,
            "content": dict(clip_box),
            "inner": {"w": inner_w, "h": inner_h},
            "masks": [mask.to_dict() for mask in scene.masks],
            "zoom": scene.zoom.to_dict() if scene.zoom else None,
            "focus": scene.focus.to_dict() if scene.focus else None,
            "followed": [stop._asdict() for stop in stops],
            "push_in": round(_push_in_amount(ctx, scene), 4),
            # Where a source pixel lands in the 1080x1920 frame. QA uses it to
            # verify a privacy mask on the rendered pixels rather than trusting
            # the plan.
            "projection": {
                "source_size": list(source_size),
                "cropped_size": [crop["w"], crop["h"]],
                "scale": round(layoutable["scale"], 6),
                "clip_size": [inner_w, inner_h],
                "offset": [clip_box["x"], clip_box["y"]],
                "zoom_origin": [
                    (scene.zoom.x if scene.zoom else 0) + crop["x"],
                    (scene.zoom.y if scene.zoom else 0) + crop["y"],
                ],
                "fit": scene.fit,
            },
        }
    )
    return _finish_segment_args(ctx, scene, args)


def _stick_beside(ctx: Context, scene: Scene, clip: Dict, crop: Dict, scale: float) -> None:
    """Stickers over a recording: off its masks, and off what it is about."""
    origin_x = crop["x"] + (scene.zoom.x if scene.zoom else 0)
    origin_y = crop["y"] + (scene.zoom.y if scene.zoom else 0)

    def shown(rect) -> Dict[str, float]:
        left = max(clip["x"], clip["x"] + (rect.x - origin_x) * scale)
        top = max(clip["y"], clip["y"] + (rect.y - origin_y) * scale)
        right = min(clip["x"] + clip["w"], clip["x"] + (rect.x + rect.w - origin_x) * scale)
        low = min(clip["y"] + clip["h"], clip["y"] + (rect.y + rect.h - origin_y) * scale)
        return {"x": left, "y": top, "w": max(0.0, right - left), "h": max(0.0, low - top)}
    masks = [shown(mask) for mask in scene.masks]
    blocked = ctx.printer.blocks(scene, "title") + [(mask, 20.0, 0.0) for mask in masks]
    ctx.printer.stick(scene, ctx.stage(scene), blocked, [m for m in masks if m["w"] and m["h"]])


def terminal_reveals(scene: Scene) -> List[float]:
    """When each line appears. Explicit ``at`` wins; otherwise cascade."""
    count = len(scene.lines)
    step = max(0.16, (scene.duration - 0.7) / max(1, count))
    reveals = []
    for index, line in enumerate(scene.lines):
        reveals.append(line.at if line.at is not None else round(index * step, 3))
    return reveals


def terminal_text(line) -> str:
    """What a transcript line reads as on screen: commands keep their prompt."""
    return line.text if line.kind != "command" else "$ " + line.text.lstrip("$ ")


def fit_terminal_type(lines: Sequence[str], usable_w: int, usable_h: int,
                      config: Dict, commands: Sequence[int] = (),
                      whole_from: int = 0) -> Dict:
    """Pick the largest readable type that fits this transcript in this box.

    Terminal scenes used to draw a fixed 32 px into a fixed card, which on a
    phone meant unreadable text floating in three quarters of empty black.
    Here the type grows until either the longest line or the whole block runs
    out of room, and the card is then cut down to the block. ``commands`` are
    the lines somebody would type: one of those is shrunk to the floor before
    it is broken, and then only between arguments. ``whole_from`` breaks it
    sooner, when it could not be that size in one piece.
    """
    advance = float(config["mono_advance"])
    spacing = float(config["line_spacing"])
    minimum = int(config["min_font_size"])
    maximum = int(config["max_font_size"])
    for index in commands:
        whole = int(usable_w / (max(1, len(lines[index])) * advance))
        if whole >= max(minimum, whole_from):
            maximum = min(maximum, whole)

    def layout_at(size: int) -> Dict:
        max_chars = max(8, int(usable_w / (size * advance)))
        rows = []  # type: List[Dict]
        for index, text in enumerate(lines):
            if not text.strip():
                rows.append({"text": "", "line": index})
                continue
            parts = (wrap_command(text, max_chars) if index in commands
                     else captions.wrap(text, max_chars, max_lines=3))
            for part in parts:
                rows.append({"text": part, "line": index})
        line_height = int(round(size * (1.0 + spacing)))
        widest = max((len(row["text"]) for row in rows), default=0)
        return {
            "font_size": size,
            "line_height": line_height,
            "rows": rows,
            "max_chars": max_chars,
            "fits": (widest * size * advance <= usable_w
                     and len(rows) * line_height <= usable_h),
        }

    for size in range(maximum, minimum - 1, -2):
        candidate = layout_at(size)
        if candidate["fits"]:
            return candidate
    # Nothing fits: fall back to the floor rather than shrinking below it, and
    # say so, so the legibility check can report an honest number.
    return layout_at(minimum)


def _typewriter_filters(ctx: Context, scene: Scene, text: str, font_size: int,
                        colour: str, x: int, y: int, start: float,
                        span: float, chunk: int) -> List[str]:
    """Type a line out a couple of characters at a time, with a caret.

    One ``drawtext`` per prefix, each enabled for its own slice of time. The
    ranges touch rather than leave a gap: a prefix is a prefix, so a frame of
    overlap draws the same glyphs twice instead of blinking.
    """
    cuts = list(range(chunk, len(text), chunk))
    steps = len(cuts) + 1
    step = max(0.012, span / float(steps))
    filters = []
    for index, cut in enumerate(cuts):
        begin = start + index * step
        filters.append(
            ctx.draw(scene.id, "terminal", text[:cut] + "_", ctx.mono, font_size,
                     colour, str(x), str(y),
                     enable="between(t,%.3f,%.3f)" % (begin, begin + step))
        )
    filters.append(
        ctx.draw(scene.id, "terminal", text, ctx.mono, font_size, colour,
                 str(x), str(y), enable="gte(t,%.3f)" % (start + len(cuts) * step))
    )
    return filters


# Smallest share of the stage a terminal card may shrink to, and the widest
# leading it may open up to spend the slack.
MIN_TERMINAL_CARD_FILL = 0.74
MAX_TERMINAL_LEADING = 2.0
# A look breaks a command that would be smaller than this in one piece.
WHOLE_COMMAND_FROM = 54


def _render_terminal(ctx: Context, scene: Scene, spare: int = 0) -> List[str]:
    """``spare`` is what a look keeps free under the transcript for a sticker."""
    region = ctx.stage(scene)
    region = dict(region, h=region["h"] - spare)
    config = ctx.preset["terminal"]
    chrome = int(config["chrome_height"])
    pad_x = int(config["padding_x"])
    pad_top = int(config["padding_top"])
    pad_bottom = int(config["padding_bottom"])

    texts = [terminal_text(line) for line in scene.lines]
    fitted = fit_terminal_type(
        texts, region["w"] - 2 * pad_x,
        region["h"] - chrome - pad_top - pad_bottom, config,
        [index for index, line in enumerate(scene.lines) if line.kind == "command"],
        WHOLE_COMMAND_FROM if ctx.printer else 0)
    if not fitted["fits"] and spare:
        return []
    if not fitted["fits"]:
        # Shrinking further would go under the legibility floor, and drawing
        # it anyway would push text through the caption band. Say so instead.
        raise RenderError(
            "terminal scene %s does not fit the stage at the %d px floor: %d "
            "rows of up to %d characters. Split it into two scenes or shorten "
            "the lines." % (scene.id, int(config["min_font_size"]),
                            len(fitted["rows"]), fitted["max_chars"])
        )
    font_size = fitted["font_size"]
    line_height = fitted["line_height"]
    rows = fitted["rows"]

    # The card is cut to the transcript, down to a floor: a two-line card
    # floating in a tall stage is the same dead-black frame in miniature. Any
    # slack is spent on leading and on centring the block, not on empty space
    # below it.
    content_h = chrome + pad_top + len(rows) * line_height + pad_bottom
    card_h = min(region["h"], max(content_h,
                                  int(region["h"] * MIN_TERMINAL_CARD_FILL)))
    inner_h = card_h - chrome - pad_top - pad_bottom
    line_height = min(int(font_size * MAX_TERMINAL_LEADING),
                      max(line_height, inner_h // max(1, len(rows))))
    block_h = len(rows) * line_height
    card = {
        "x": region["x"], "w": region["w"], "h": card_h,
        "y": region["y"] + max(0, (region["h"] - card_h) // 2),
    }

    x = card["x"] + pad_x
    top = card["y"] + chrome + pad_top + max(0, (inner_h - block_h) // 2)
    reveals = terminal_reveals(scene)
    if ctx.printer:
        background = _background_input(ctx, scene, card)
        advance = fontmetrics.text_width("0", ctx.mono, font_size)
        ctx.printer.add_rows(scene, [
            ({"x": x, "y": top + index * line_height, "w": len(row["text"]) * advance,
              "h": font_size}, reveals[row["line"]], row["text"])
            for index, row in enumerate(rows) if row["text"]])
        room = ctx.stage(scene)
        if not ctx.printer.stick(scene, room, ctx.printer.blocks(scene, "title", "row"),
                                 last=False):
            args = []  # type: List[str]
            for more in ctx.printer.SPARE:
                if more > spare:
                    ctx.printer.forget(scene)
                    args = _render_terminal(ctx, scene, more)
                    break
            if args or spare:
                return args
            _background_input(ctx, scene, card)     # as it was: the sticker is left out
            ctx.printer.stick(scene, room, ctx.printer.blocks(scene, "title", "row"))
    else:
        background = _background_input(ctx, scene)

    chain = [
        drawbox(card["x"], card["y"], card["w"], card["h"],
                ctx.colour("terminal_background")),
    ]
    if not ctx.printer:
        chain += _chrome_filters(ctx, card, chrome)
        chain.append(
            drawbox(card["x"], card["y"], card["w"], card["h"], ctx.colour("border"), 2)
        )

    colour_for = {
        "command": ctx.colour("terminal_command"),
        "output": ctx.colour("terminal_text"),
        "result": ctx.colour("terminal_result"),
    }
    mono = ctx.mono
    chunk = int(config["typewriter_chunk"])

    for row_index, row in enumerate(rows):
        if not row["text"]:
            continue
        line = scene.lines[row["line"]]
        reveal = reveals[row["line"]]
        colour = colour_for.get(line.kind, ctx.colour("terminal_text"))
        y = top + row_index * line_height
        parts = [item["text"] for item in rows if item["line"] == row["line"]]
        if line.kind == "command" and (len(parts) == 1 or ctx.printer):
            following = [value for value in reveals if value > reveal]
            until = min(following) if following else scene.duration
            span = max(0.2, min(0.75, (until - reveal) * 0.7))
            whole = float(sum(map(len, parts)))
            before = rows[:row_index]
            typed = sum(len(item["text"]) for item in before if item["line"] == row["line"])
            chain += _typewriter_filters(ctx, scene, row["text"], font_size, colour, x, y,
                                         reveal + span * typed / whole,
                                         span * len(row["text"]) / whole, chunk)
        else:
            shown = "gte(t,%.3f)" % reveal
            if ctx.flat and line.kind == "result":      # a look prints its result on a block
                advance = fontmetrics.text_width("0", mono, font_size)
                chain.append(drawbox(x - 10, y - font_size // 4,
                                     int(len(row["text"]) * advance) + 20,
                                     min(line_height, int(font_size * 1.4)), colour)
                             + ":enable=" + esc.filter_option(shown))
                colour = ctx.colour("terminal_result_ink")
            chain.append(
                ctx.draw(scene.id, "terminal", row["text"], mono, font_size,
                         colour, str(x), str(y), enable=shown)
            )

    chain += _type_filters(ctx, scene)
    args = background + ["-vf", ",".join(chain)]
    ctx.geometry.append(
        {
            "scene": scene.id,
            "type": "terminal",
            "start_time": round(scene.start_time, 3),
            "duration": round(scene.duration, 3),
            "card": card,
            "content": {"x": card["x"], "y": card["y"],
                        "w": card["w"], "h": card["h"]},
            "font_size": font_size,
            "rows": len(rows),
            "fits": fitted["fits"],
        }
    )
    return _finish_segment_args(ctx, scene, args)


ARTIFACT_CAPTION_SIZE = 40


def _render_artifact(ctx: Context, scene: Scene) -> List[str]:
    region = ctx.stage(scene)
    padding = int(ctx.layout["card_padding"])
    caption_height = (ARTIFACT_CAPTION_SIZE + 36) if scene.caption.strip() else 0
    region = dict(region, h=region["h"] - caption_height)
    source_size = ffmpeg.probe(scene.source).display_size() or (4, 3)
    focus = scene.focus.to_dict() if scene.focus else None
    stops = _followed(scene, region, padding, {
        "x": 0, "y": 0, "w": source_size[0], "h": source_size[1]}, scene.duration)
    if stops:
        focus = {key: getattr(stops[0], key) for key in "xywh"}
    layoutable = fill_region(region, source_size[0], source_size[1], focus, padding,
                             "fill" if focus else "contain")
    card, clip_box, crop = layoutable["card"], layoutable["clip"], layoutable["crop"]

    clip = []  # type: List[str]
    if len(stops) > 1:
        clip.append("crop=%d:%d:x=%s:y=%s" % (
            crop["w"], crop["h"],
            esc.filter_option(_pan(stops, "x", source_size[0] - crop["w"])),
            esc.filter_option(_pan(stops, "y", source_size[1] - crop["h"]))))
    elif (crop["w"], crop["h"]) != tuple(source_size) or crop["x"] or crop["y"]:
        clip.append("crop=%d:%d:%d:%d" % (crop["w"], crop["h"], crop["x"], crop["y"]))
    clip += ["scale=%d:%d:flags=lanczos" % (clip_box["w"], clip_box["h"]),
             "setsar=1", "fps=%d" % ctx.fps]
    clip += _push_in_filters(ctx, scene, clip_box["w"], clip_box["h"],
                             int(round(scene.duration * ctx.fps)))

    graph = [
        "[1:v]" + ",".join(clip) + "[clip]",
        "[0:v]" + ",".join(_card_filters(ctx, ctx.colour("surface"), card)) + "[bg]",
        "[bg][clip]overlay=x=%d:y=%d[withclip]" % (clip_box["x"], clip_box["y"]),
    ]
    tail = []
    if scene.caption.strip() and not ctx.printer:
        tail.append(
            ctx.draw(scene.id, "caption", scene.caption, "sans",
                     ARTIFACT_CAPTION_SIZE, ctx.colour("muted"),
                     "(w-text_w)/2", str(card["y"] + card["h"] + 30))
        )
    tail += _type_filters(ctx, scene)
    if tail:
        graph.append("[withclip]" + ",".join(tail) + "[out]")
        final_label = "[out]"
    else:
        final_label = "[withclip]"

    legend = {"captioned": (scene.caption, card["y"] + card["h"] + 16)} if (
        ctx.printer and scene.caption.strip()) else {}
    args = _background_input(ctx, scene, card, **legend)
    if ctx.printer:
        ctx.printer.stick(scene, ctx.stage(scene), ctx.printer.blocks(scene, "title"))
    args += ["-loop", "1", "-t", "%.3f" % scene.duration, "-i", str(scene.source)]
    args += ["-filter_complex", ";".join(graph), "-map", final_label]
    ctx.geometry.append(
        {
            "scene": scene.id,
            "type": "artifact",
            "start_time": round(scene.start_time, 3),
            "duration": round(scene.duration, 3),
            "card": card,
            "content": dict(clip_box),
            "push_in": round(_push_in_amount(ctx, scene), 4),
        }
    )
    return _finish_segment_args(ctx, scene, args)


SPLIT_GAP = 22
SPLIT_LABEL_SIZE = 38


def _panel_still(ctx: Context, scene: Scene, index: int, panel) -> str:
    """Freeze one panel's source frame into the work directory.

    A still rather than a moving clip on purpose: a before/after is a
    comparison, and two clips playing at once is two things to watch.
    """
    name = "split-%s-%d.png" % (scene.id, index)
    destination = ctx.work / name
    if not destination.is_file():
        seek = ["-ss", "%.3f" % panel.at] if panel.at > 0 else []
        fills = [drawbox(mask.x, mask.y, mask.w, mask.h, ctx.colour("mask"))
                 for mask in panel.masks]
        ffmpeg.ffmpeg(
            seek + ["-i", str(panel.source)]
            + (["-vf", ",".join(fills)] if fills else [])
            + ["-frames:v", "1", "-update", "1", name],
            cwd=ctx.work,
        )
    if not destination.is_file():
        raise RenderError("could not freeze panel %d of scene %s" % (index, scene.id))
    return name


def _render_split(ctx: Context, scene: Scene) -> List[str]:
    """Two stacked panels: the rush as recorded, and the same thing framed."""
    region = ctx.stage(scene)
    padding = int(ctx.layout["card_padding"])
    count = len(scene.panels)
    panel_h = (region["h"] - SPLIT_GAP * (count - 1)) // count

    args = []  # type: List[str]
    graph = []  # type: List[str]
    overlays = []  # type: List[Dict]
    background = "[0:v]"

    for index, panel in enumerate(scene.panels):
        still = _panel_still(ctx, scene, index, panel)
        size = ffmpeg.probe(ctx.work / still).display_size() or (16, 9)
        band = {"x": region["x"], "y": region["y"] + index * (panel_h + SPLIT_GAP),
                "w": region["w"], "h": panel_h}
        if panel.label.strip():
            band = dict(band, y=band["y"] + SPLIT_LABEL_SIZE + 12,
                        h=band["h"] - SPLIT_LABEL_SIZE - 12)
        layoutable = fill_region(
            band, size[0], size[1],
            panel.focus.to_dict() if panel.focus else None, padding, panel.fit,
        )
        args += ["-loop", "1", "-t", "%.3f" % scene.duration,
                 "-i", str(ctx.work / still)]
        overlays.append({"panel": panel, "band": band, "layout": layoutable})
        clip = layoutable["clip"]
        crop = layoutable["crop"]
        chain = []
        if (crop["w"], crop["h"]) != tuple(size) or crop["x"] or crop["y"]:
            chain.append("crop=%d:%d:%d:%d" % (crop["w"], crop["h"], crop["x"], crop["y"]))
        chain += ["scale=%d:%d:flags=lanczos" % (clip["w"], clip["h"]),
                  "setsar=1", "fps=%d" % ctx.fps]
        graph.append("[%d:v]%s[p%d]" % (index + 1, ",".join(chain), index))

    args = _background_input(ctx, scene, *[item["layout"]["card"] for item in overlays]) + args
    if ctx.printer:
        ctx.printer.stick(scene, ctx.stage(scene), ctx.printer.blocks(scene, "title"))
    cards = []  # type: List[str]
    for item in overlays:
        cards += _card_filters(ctx, ctx.colour("surface"), item["layout"]["card"])
    labels = []  # type: List[str]
    for index, item in enumerate(overlays):
        panel = item["panel"]
        if not panel.label.strip():
            continue
        card = item["layout"]["card"]
        if ctx.printer:     # over the art of the look
            wide = fontmetrics.text_width(panel.label.upper(), "sans_bold", SPLIT_LABEL_SIZE)
            labels.append(drawbox(card["x"], card["y"] - SPLIT_LABEL_SIZE - 20, int(wide) + 12,
                                  SPLIT_LABEL_SIZE + 14, ctx.colour("background")))
        labels.append(
            ctx.draw(scene.id, "panel_label", panel.label.upper(), "sans_bold",
                     SPLIT_LABEL_SIZE,
                     ctx.colour("accent_text") if index else ctx.colour("muted"),
                     str(card["x"] + 4), str(card["y"] - SPLIT_LABEL_SIZE - 14))
        )
    graph.append(background + ",".join(cards + labels) + "[bg]")

    previous = "[bg]"
    for index, item in enumerate(overlays):
        clip = item["layout"]["clip"]
        label = "[s%d]" % index
        graph.append("%s[p%d]overlay=x=%d:y=%d%s"
                     % (previous, index, clip["x"], clip["y"], label))
        previous = label

    tail = _type_filters(ctx, scene)
    if tail:
        graph.append(previous + ",".join(tail) + "[out]")
        previous = "[out]"

    args += ["-filter_complex", ";".join(graph), "-map", previous]
    content_top = overlays[0]["layout"]["card"]
    content_bottom = overlays[-1]["layout"]["card"]
    ctx.geometry.append(
        {
            "scene": scene.id,
            "type": "split",
            "start_time": round(scene.start_time, 3),
            "duration": round(scene.duration, 3),
            "card": content_top,
            "content": {
                "x": min(item["layout"]["card"]["x"] for item in overlays),
                "y": content_top["y"],
                "w": max(item["layout"]["card"]["w"] for item in overlays),
                "h": content_bottom["y"] + content_bottom["h"] - content_top["y"],
            },
            "panels": [panel.to_dict() for panel in scene.panels],
        }
    )
    return _finish_segment_args(ctx, scene, args)


_SCENE_RENDERERS = {
    "title": _render_title,
    "cta": _render_title,
    "capture": _render_capture,
    "terminal": _render_terminal,
    "artifact": _render_artifact,
    "split": _render_split,
}


def build_cues(plan: EditPlan, track, preset: Dict) -> List["captions.Cue"]:
    """The captions of this engine, wrapped for the face they are drawn in."""
    return captions.build_cues(
        plan, track, float(preset["voice"]["lead_in"]),
        max_chars=int(preset["caption"].get("max_chars", captions.MAX_CHARS_PER_LINE)))


def caption_band(preset: Dict) -> Dict[str, int]:
    """Where burned-in captions live, in output pixels.

    libass places an ``Alignment: 2`` line ``MarginV`` above the bottom edge,
    so the band grows upwards from there by at most two lines plus its box.
    The proof stage must stop before this band, or the captions sit on top of
    the one thing the viewer came to check.
    """
    if preset.get("look"):
        from democut import flatart
        return {"top": flatart.STAGE_END + 6, "bottom": flatart.FOOT}
    style = preset["caption"]
    height = int(preset["output"]["height"])
    size = int(style["size"])
    padding = int(style.get("box_padding", 20))
    block = int(round(2 * size * 1.25)) + padding
    bottom = height - int(style["margin_v"])
    return {"top": bottom - block, "bottom": bottom}


def legibility_report(ctx: Context) -> Dict:
    """The numbers QA judges the frame's readability by.

    Written at render time because the renderer is the only place that knows
    the sizes it chose; QA re-measures the result on real pixels rather than
    taking this at face value.
    """
    from democut.plan import PROOF_TYPES

    frame_area = float(ctx.width * ctx.height)
    body = [item for item in ctx.text_metrics if item["role"] in BODY_ROLES]
    fine = [item for item in ctx.text_metrics if item["role"] in FINE_PRINT_ROLES]
    by_role = {}  # type: Dict[str, int]
    for item in ctx.text_metrics:
        by_role[item["role"]] = min(by_role.get(item["role"], 10 ** 6),
                                    item["size_px"])

    band = caption_band(ctx.preset)
    proof = []
    overlap = []
    for entry in ctx.geometry:
        content = entry.get("content")
        if not content or entry["type"] not in PROOF_TYPES:
            continue
        proof.append(
            {
                "scene": entry["scene"],
                "rect": content,
                "area_ratio": round(content["w"] * content["h"] / frame_area, 4),
                "height_ratio": round(content["h"] / float(ctx.height), 4),
            }
        )
        if content["y"] + content["h"] > band["top"]:
            overlap.append(entry["scene"])

    return {
        "frame": [ctx.width, ctx.height],
        # The band QA re-measures in. It is a layout constant, not a claim
        # about any particular scene: outside it live the label chip, the
        # captions and the source stamp, which would otherwise make every
        # frame look like it was full of proof.
        "stage": ctx.stage(None),
        "min_body_text_px": min((item["size_px"] for item in body), default=None),
        "min_fine_print_px": min((item["size_px"] for item in fine), default=None),
        "text_px_by_role": by_role,
        "caption_band": band,
        "proof_scenes": proof,
        "max_proof_area_ratio": max((item["area_ratio"] for item in proof),
                                    default=0.0),
        "proof_over_caption_band": overlap,
    }


# Raised when the same scene is drawn differently: segments made before are not reused.
DRAWING = 3


def _segment_cache_key(ctx: Context, scene: Scene) -> str:
    """Hash of exactly what can change a segment's bytes.

    ``scene.raw`` is the literal input JSON for this scene: no derived field
    such as ``start_time`` enters the key, so an earlier scene changing length
    does not invalidate this one.
    """
    payload = {
        "drawing": DRAWING,
        "scene": scene.raw,
        "duration": round(scene.duration, 6),
        "preset_name": ctx.plan.preset,
        "preset": ctx.preset,
        "output": {"w": ctx.width, "h": ctx.height, "fps": ctx.fps},
        "source_label": ctx.plan.source_label,
    }
    sources = [scene.source] if scene.source else []
    sources += [panel.source for panel in scene.panels]
    if ctx.printer:
        payload["ground"] = ctx.printer.key(scene.id)
    stats = []
    for source in sources:
        try:
            stat = Path(source).stat()
            stats.append([stat.st_size, int(stat.st_mtime_ns)])
        except OSError:
            pass
    if stats:
        payload["source_stat"] = stats
    if scene.type == "cta" and not endcard.branded(ctx.plan):
        payload["end_card"] = [endcard.of(ctx.plan), endcard.stat(ctx.plan)]
    if getattr(ctx.plan, "episode", None):
        payload["episode"] = episode.mark(ctx.plan)
    return cache_module.content_key(payload)


def render_segments(ctx: Context, cache: Optional["cache_module.RenderCache"] = None) -> List[str]:
    outputs = []
    for index, scene in enumerate(ctx.plan.scenes):
        activity.within(index / float(len(ctx.plan.scenes)), "scene %s" % scene.id)
        name = "seg-%02d-%s.mp4" % (index, scene.id)
        renderer = _SCENE_RENDERERS.get(scene.type)
        if not renderer:
            raise RenderError("no renderer for scene type %r" % scene.type)
        args = renderer(ctx, scene)
        destination = ctx.work / name
        key = _segment_cache_key(ctx, scene) if cache else None
        hit = bool(cache) and cache.fetch("segments", scene.id, key, ".mp4", destination)
        if not hit:
            if ctx.printer:
                ctx.printer.print_ground(scene.id, ctx.fonts_dir)
            ffmpeg.ffmpeg(args + [name], cwd=ctx.work)
            if not destination.is_file():
                raise RenderError("segment %s was not produced" % name)
            if cache:
                cache.store("segments", scene.id, key, ".mp4", destination)
        outputs.append(name)
    return outputs


# --------------------------------------------------------------------------
# Audio
# --------------------------------------------------------------------------

def render_audio(ctx: Context, track) -> str:
    """Place every spoken block on the timeline and normalise the result."""
    lead_in = float(ctx.preset["voice"]["lead_in"])
    audio_cfg = ctx.preset["audio"]
    total = ctx.plan.total_duration
    inputs = ["-f", "lavfi", "-t", "%.6f" % total,
              "-i", "anullsrc=r=%d:cl=mono" % voice_module.SAMPLE_RATE]
    graph = []  # type: List[str]
    labels = ["[0:a]"]
    for scene in ctx.plan.scenes:
        block = track.by_scene(scene.id) if track else None
        if not block or not block["wav"]:
            continue
        inputs += ["-i", str(block["wav"])]
        graph.append("[%d:a]adelay=%d:all=1[a%d]" % (
            len(labels), int(round(captions.voice_origin(scene, lead_in) * 1000)),
            len(labels)))
        labels.append("[a%d]" % len(labels))
    graph.append("%samix=inputs=%d:duration=first:normalize=0[raw]"
                 % ("".join(labels), len(labels)))
    graph.append(
        "[raw]loudnorm=I=%.1f:TP=%.1f:LRA=%.1f,aresample=%d[aout]"
        % (float(audio_cfg["loudness_lufs"]), float(audio_cfg["true_peak_dbfs"]),
           float(audio_cfg["lra"]), voice_module.SAMPLE_RATE)
    )

    output = "voice.wav"
    args = inputs + [
        "-filter_complex", ";".join(graph),
        "-map", "[aout]",
        "-ac", "1", "-ar", str(voice_module.SAMPLE_RATE),
        "-c:a", "pcm_s16le",
        "-t", "%.3f" % total,
        output,
    ]
    ffmpeg.ffmpeg(args, cwd=ctx.work)
    return output


# --------------------------------------------------------------------------
# Final assembly
# --------------------------------------------------------------------------

def render_final(ctx: Context, segments: Sequence[str], audio: str,
                 track, output: Path, crf: int = 20,
                 encode_preset: str = "medium") -> None:
    args = []  # type: List[str]
    for segment in segments:
        args += ["-i", segment]
    args += ["-i", audio]

    concat_inputs = "".join("[%d:v]" % index for index in range(len(segments)))
    graph = ["%sconcat=n=%d:v=1:a=0[v]" % (concat_inputs, len(segments))]
    if ctx.printer:
        sheet = ctx.printer.over(track, float(ctx.preset["voice"]["lead_in"]))
        printed, _, label = sheet.graph(ctx.work, "over", "[v]", 0, ctx.plan.total_duration,
                                        ctx.fonts_dir)
        graph += printed + ["%snull[vsub]" % label]
    else:
        graph.append("[v]ass=filename=captions.ass:fontsdir=%s[vsub]"
                     % esc.filter_path(ctx.fonts_dir))
    progress_height = int(ctx.layout.get("progress_height", 0))
    if progress_height:
        # A plain accent rule that fills as the video plays: no transition, no
        # animation on the content itself.
        graph.append(
            "[vsub]drawbox=x=0:y=0:w=%s:h=%d:color=%s:t=fill[vout]"
            % (
                esc.filter_option(
                    "%d*t/%.3f" % (ctx.width, max(0.001, ctx.plan.total_duration))
                ),
                progress_height,
                ctx.colour("accent_text"),
            )
        )
        video_label = "[vout]"
    else:
        video_label = "[vsub]"

    args += [
        "-filter_complex", ";".join(graph),
        "-map", video_label,
        "-map", "%d:a" % len(segments),
        "-c:v", "libx264", "-profile:v", "high", "-level", "4.0",
        "-preset", encode_preset, "-crf", str(crf),
        "-pix_fmt", "yuv420p", "-r", str(ctx.fps), "-g", str(ctx.fps * 2),
    ] + ffmpeg.cfr_flag() + [
        "-c:a", "aac", "-b:a", "160k", "-ar", str(voice_module.SAMPLE_RATE), "-ac", "2",
        "-movflags", "+faststart",
        "-shortest",
        str(Path(output).resolve()),
    ]
    ffmpeg.ffmpeg(args, cwd=ctx.work)


def render_cover(ctx: Context, segment: str, output: Path) -> None:
    """The hook in big type, over its own scene thrown out of focus."""
    hook = ctx.plan.scenes[0]
    text = hook.title or hook.headline or hook.voice or ctx.plan.project
    usable = ctx.width - 2 * int(ctx.layout["safe_side"])
    for size in range(220, 90, -4):
        lines, set_at = ctx.set_title(text, usable, size, 5)
        if set_at == size and (ctx.title_font != "sans_bold"
                               or max(map(len, lines)) <= estimate_max_chars(usable, size)):
            break
    size = set_at
    line_height = int(size * 1.12)
    top = (ctx.height - line_height * len(lines)) // 2
    chain = ["boxblur=30:2", drawbox(0, 0, ctx.width, ctx.height,
                                     ctx.colour("background", 0.62)),
             drawbox((ctx.width - 160) // 2, top - 70, 160, 14, ctx.colour("accent_text"))]
    chain += [drawtext(ctx.pool, line, ctx.font(ctx.title_font), size, ctx.colour("text"),
                       "(w-text_w)/2", str(top + index * line_height))
              for index, line in enumerate(lines)]
    number = episode.mark(ctx.plan, True)
    if number:
        chain.append(drawtext(ctx.pool, number, ctx.font("sans_bold"), 56, ctx.colour("text"),
                              "(w-text_w)/2", str(top - 160)))
    ffmpeg.ffmpeg(
        ["-ss", "0.6", "-i", segment, "-vf", ",".join(chain), "-frames:v", "1", "-update", "1",
         str(Path(output).resolve())],
        cwd=ctx.work,
    )


def render_contact_sheet(source, output, columns: int = 4, rows: int = 3,
                         font: Optional[Path] = None) -> Dict:
    """Timestamped frame grid, so timecodes can be chosen by looking at it."""
    info = ffmpeg.probe(source)
    duration = info.duration or 0.0
    count = columns * rows
    if duration <= 0:
        raise RenderError("cannot build a contact sheet for a zero-length source")
    step = duration / float(count)
    font = font or assets.font_path("mono")
    chain = (
        "fps=%s,scale=460:-2,"
        "drawtext=fontfile=%s:text=%s:fontcolor=white:fontsize=22:"
        "box=1:boxcolor=0x000000@0.65:boxborderw=6:x=8:y=8,"
        "tile=%dx%d:padding=6:margin=6"
        % (
            "1/%.6f" % step,
            esc.filter_path(font),
            esc.filter_option("%{pts:hms}"),
            columns, rows,
        )
    )
    ffmpeg.ffmpeg(
        ["-i", str(source), "-vf", chain, "-frames:v", "1", "-update", "1",
         "-q:v", "3", str(output)]
    )
    return {
        "source": str(source),
        "duration": round(duration, 3),
        "grid": "%dx%d" % (columns, rows),
        "interval": round(step, 3),
    }


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

class RenderResult(object):
    def __init__(self, out_dir: Path):
        self.out_dir = Path(out_dir)
        self.report = {}  # type: Dict
        self.warnings = []  # type: List[str]

    @property
    def final(self) -> Path:
        return self.out_dir / "final.mp4"

    def path(self, name: str) -> Path:
        return self.out_dir / name


def _apply_brand_defaults(plan: EditPlan, brand: Dict) -> None:
    """Fill in only what the plan left unset (see ``EditPlan.explicit``)."""
    voice = brand.get("voice") or {}
    if voice.get("name") and not plan.explicit.get("voice_name"):
        plan.voice_name = voice["name"]
    if voice.get("rate") and not plan.explicit.get("voice_rate"):
        plan.voice_rate = int(voice["rate"])
    if voice.get("engine") and not plan.explicit.get("voice_engine"):
        plan.voice_engine = voice["engine"]
    if brand.get("source_label") and not plan.explicit.get("source_label"):
        plan.source_label = brand["source_label"]


def preset_for(plan: EditPlan, brand: Optional[Dict] = None) -> Tuple[Dict, List[str]]:
    """The plan's preset wearing its brand, then its style; and what the style
    had to adjust to stay readable."""
    preset = presets.load(plan.preset)
    accent = None
    if brand:
        preset = brand_module.apply_to_preset(preset, brand)
        accent = (brand.get("colours") or {}).get("accent")
    preset, notices = style_module.dress(preset, plan.style, accent)
    return preset, list(plan.style_notices) + notices


def render(
    plan: EditPlan,
    out_dir,
    voice_engine: str = "auto",
    voice_dir=None,
    keep_work: bool = False,
    crf: int = 20,
    encode_preset: str = "medium",
    use_cache: bool = True,
    brand: Optional[Dict] = None,
) -> RenderResult:
    """Render a validated plan into a postable folder."""
    # Absolute from here on: FFmpeg runs with cwd set to the work directory,
    # so a relative output path would be resolved against the wrong place.
    out_dir = Path(out_dir).resolve()
    inputs = [scene.source for scene in plan.scenes if scene.source]
    inputs += [panel.source for scene in plan.scenes for panel in scene.panels]
    if plan.path:
        inputs.append(plan.path)
    narration = voice_dir or plan.voice_dir
    if narration and Path(narration).is_dir():
        inputs.extend(Path(narration).iterdir())
    if plan.voice_file:
        inputs.append(plan.voice_file)
    plat.protect_inputs(inputs, out_dir)
    for scene in plan.scenes:
        for index, panel in enumerate(scene.panels):
            info = ffmpeg.probe(panel.source)
            size = info.display_size()
            if not size:
                raise RenderError(
                    "split %s panel %d has no video stream" % (scene.id, index)
                )
            if panel.at and info.duration is not None and panel.at > info.duration:
                raise RenderError(
                    "split %s panel %d asks for a frame past the end of its source"
                    % (scene.id, index)
                )
            if panel.focus and (panel.focus.x + panel.focus.w > size[0]
                                or panel.focus.y + panel.focus.h > size[1]):
                raise RenderError(
                    "split %s panel %d focus exceeds displayed bounds"
                    % (scene.id, index)
                )
        if scene.type == "artifact" and scene.focus:
            size = ffmpeg.probe(scene.source).display_size() or (0, 0)
            if scene.focus.x + scene.focus.w > size[0] or scene.focus.y + scene.focus.h > size[1]:
                raise RenderError("artifact %s focus exceeds displayed bounds" % scene.id)
        if scene.type != "capture":
            continue
        info = ffmpeg.probe(scene.source)
        size = info.display_size()
        if not size:
            raise RenderError("capture %s has no video stream" % scene.id)
        if info.duration is None or scene.end > info.duration + 1.0 / 30:
            raise RenderError("capture %s range exceeds media duration" % scene.id)
        rectangles = list(scene.masks)
        rectangles += [rect for rect in (scene.zoom, scene.focus) if rect]
        for rect in rectangles:
            if rect.x + rect.w > size[0] or rect.y + rect.h > size[1]:
                raise RenderError("capture %s rectangle exceeds displayed bounds" % scene.id)
    out_dir.mkdir(parents=True, exist_ok=True)
    work = plat.fresh_folder(out_dir / ".work")

    if brand:
        _apply_brand_defaults(plan, brand)
    preset, notices = preset_for(plan, brand)
    ctx = Context(plan, work, preset)
    result = RenderResult(out_dir)
    result.warnings.extend(unsupported_features(plan, ctx.look))
    render_cache = cache_module.RenderCache(out_dir / ".cache" if use_cache else None,
                                            enabled=use_cache)

    missing = assets.missing_fonts()
    if missing:
        raise RenderError(
            "bundled fonts missing: %s -- reinstall the package" % ", ".join(missing)
        )

    # 1. Voice first: the measured durations decide the timeline.
    activity.stage(0.03, 0.2, "voice")
    track = voice_module.synthesize_plan(
        plan, work / "voice", engine_name=voice_engine, voice_dir=voice_dir,
        cache=render_cache,
    )
    resolve_timeline(plan, ctx.fps)
    for _ in plan.scenes:
        if not place_voices(plan, float(preset["voice"]["lead_in"])):
            break
        resolve_timeline(plan, ctx.fps)
    result.warnings.extend(track.warnings)

    # 2. Captions, built on the measured audio.
    cues = build_cues(plan, track, preset)
    captions.write_srt(cues, out_dir / "captions.srt")
    caption_style = dict(preset["caption"])
    captions.write_ass(cues, work / "captions.ass", caption_style, ctx.width, ctx.height)

    # 3. Scenes, 4. audio, 5. final.
    activity.stage(0.2, 0.7, "scenes")
    segments = render_segments(ctx, cache=render_cache)
    activity.stage(0.7, 0.95, "assembling")
    audio = render_audio(ctx, track)
    render_final(ctx, segments, audio, track, out_dir / "final.mp4", crf=crf,
                encode_preset=encode_preset)
    activity.stage(0.95, 1.0, "cover, contact sheet and post")
    render_cover(ctx, segments[0], out_dir / "cover.png")

    # 6. Contact sheet: of the first real capture when there is one, so the
    #    sheet is a tool for choosing timecodes rather than a picture of the
    #    output.
    sheet_source = next(
        (scene.source for scene in plan.scenes if scene.type == "capture"), None
    )
    sheet_info = render_contact_sheet(
        sheet_source or (out_dir / "final.mp4"), out_dir / "contact-sheet.jpg"
    )

    post.write(plan, out_dir / "post.md", cues, track=track)
    resolved = plan.to_dict()
    resolved["rendered_with"] = {
        "preset": plan.preset,
        "voice": track.to_dict(),
        "platform": plat.describe(),
        "ffmpeg": ffmpeg.ffmpeg_bin(),
    }
    plat.write_text(
        out_dir / "edit-plan.json",
        json.dumps(resolved, indent=2, ensure_ascii=False) + "\n",
    )

    if ctx.printer:
        result.warnings.extend(ctx.printer.warnings)
    result.report = {
        "segments": segments,
        "geometry": ctx.geometry,
        "legibility": legibility_report(ctx),
        "cues": [cue.to_dict() for cue in cues],
        "voice": track.to_dict(),
        "contact_sheet": sheet_info,
        "total_duration": round(plan.total_duration, 3),
        "warnings": result.warnings,
        "style": {"knobs": plan.style, "notices": notices},
        "cache": render_cache.to_dict(),
    }
    if ctx.printer:
        result.report["layout"] = ctx.printer.layout()
    plat.write_text(
        work / "render-report.json",
        json.dumps(result.report, indent=2, ensure_ascii=False) + "\n",
    )
    # QA reads the geometry, so the report is copied out of the work directory.
    plat.write_text(
        out_dir / "render-report.json",
        json.dumps(result.report, indent=2, ensure_ascii=False) + "\n",
    )

    if not keep_work:
        shutil.rmtree(str(work), ignore_errors=True)
    return result


# --------------------------------------------------------------------------
# A/B hook variants
# --------------------------------------------------------------------------

class _VariantPlan(object):
    """Duck-typed stand-in for :class:`EditPlan`: enough for a one-scene render.

    A hook variant is deliberately never wrapped in a real ``EditPlan`` --
    that class requires a proof scene and a final CTA, which a lone hook
    candidate has neither of. This carries just the attributes ``Context``,
    ``synthesize_plan``, ``build_cues`` and ``render_final`` actually read.
    """

    def __init__(self, plan: EditPlan, variant: Scene):
        self.scenes = [variant]
        self.preset = plan.preset
        self.source_label = plan.source_label
        self.voice_name = plan.voice_name
        self.explicit = plan.explicit
        self.voice_rate = plan.voice_rate
        self.voice_engine = plan.voice_engine
        self.voice_dir = plan.voice_dir
        # One take of the main script does not hold the variants' lines.
        self.voice_file = None
        self.voice_speed = plan.voice_speed
        self.language = plan.language
        self.style, self.project = plan.style, plan.project

    @property
    def total_duration(self) -> float:
        return self.scenes[0].duration


def render_hook_variants(
    plan: EditPlan,
    out_dir,
    voice_engine: str = "auto",
    voice_dir=None,
    use_cache: bool = True,
    brand: Optional[Dict] = None,
) -> List[Dict]:
    """Render every ``hook_variants`` entry on its own, for A/B comparison.

    Each variant reuses the plan's preset and voice settings but renders
    alone -- no proof scene, no CTA -- so an editor can compare candidate
    hooks without paying for a full render of each one.
    """
    if not plan.hook_variants:
        raise RenderError("this plan has no hook_variants to render")
    if brand:
        _apply_brand_defaults(plan, brand)
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    preset, _ = preset_for(plan, brand)
    fps = int(preset["output"]["fps"])
    render_cache = cache_module.RenderCache(out_dir / ".cache" if use_cache else None,
                                            enabled=use_cache)

    results = []
    for variant in plan.hook_variants:
        work = plat.fresh_folder(out_dir / (".work-hook-%s" % variant.id))
        mini = _VariantPlan(plan, variant)

        track = voice_module.synthesize_plan(
            mini, work / "voice", engine_name=voice_engine, voice_dir=voice_dir,
            cache=render_cache,
        )
        measure_duration(variant, fps)
        ctx = Context(mini, work, preset)
        cues = build_cues(mini, track, preset)
        caption_style = dict(preset["caption"])
        captions.write_ass(cues, work / "captions.ass", caption_style, ctx.width, ctx.height)

        segments = render_segments(ctx, cache=render_cache)
        audio = render_audio(ctx, track)
        output = out_dir / ("hook-%s.mp4" % variant.id)
        render_final(ctx, segments, audio, track, output, crf=23,
                    encode_preset="veryfast")

        warnings = unsupported_features(mini, ctx.look) + list(track.warnings)
        warnings += ctx.printer.warnings if ctx.printer else []
        if variant.duration >= MAX_HOOK_END:
            warnings.append(
                "runs to %.2fs, aim for under %.1fs"
                % (variant.duration, MAX_HOOK_END)
            )
        results.append(
            {
                "id": variant.id,
                "title": variant.title,
                "path": str(output),
                "duration": round(variant.duration, 3),
                "warnings": warnings,
            }
        )
        shutil.rmtree(str(work), ignore_errors=True)
    return results
