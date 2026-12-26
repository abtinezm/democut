"""The motion engine: an edit plan rendered by Remotion instead of by filters.

The FFmpeg renderer composites still rectangles and cuts hard between them.
That is cheap, portable and -- watched on a phone -- a slideshow. This engine
keeps everything that decides *what* the video says (the plan, the voice, the
caption timing, the QA gates, the deliverables) and replaces the visual layer
with a React composition that can actually move.

The split of responsibilities is deliberate and load-bearing:

* **Python measures.** ``stage.py`` computes type sizes, wrapping, window and
  sticker rectangles, camera keyframes and the beat, because this is also the
  side that writes ``render-report.json`` -- the file QA checks against the
  decoded pixels. A renderer that laid out its own text could claim anything.
* **Remotion draws.** Materials, springs, cuts and wobble live in
  ``motion/src``. Nothing there invents a position the report does not know.

This module is the pipeline around the two: voice, timeline, soundtrack,
render, deliverables.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from democut import EXPORT, activity, assets, captions, node
from democut import cache as cache_module
from democut import ffmpeg, lengths, openings, post, sfx, stage, web_assets
from democut import platform_support as plat
from democut import render as render_module
from democut import style as style_module
from democut import voice as voice_module
from democut.plan import PROOF_TYPES, VOICE_GAP, EditPlan, place_voices, resolve_timeline
from democut.stage import MotionBuild, Staging, build

# A transition shorter than this does not read as a transition; longer than
# this and a 20-second video spends its time dissolving.
MIN_TRANSITION_FRAMES = 8
MAX_TRANSITION_FRAMES = 14

# How the effects sit against the voice: a duck of roughly 8 dB while somebody
# is speaking, back up within a fifth of a second.
DUCK = "sidechaincompress=threshold=0.02:ratio=5:attack=4:release=180"
WAVE_BARS = 96


class MotionError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Transitions and the timeline they shorten
# --------------------------------------------------------------------------

def transition_plan(plan: EditPlan, preset: Dict) -> List[Dict]:
    """One transition per scene boundary, chosen by the preset.

    The preset lists the kinds it uses and they alternate, so a six-scene
    video does not play the same move five times. Each is clamped to the
    8-14 frame window and to half of the shorter neighbour, because a
    transition longer than the scene it joins would never finish.
    """
    motion = preset["motion"]
    kinds = list(motion["transitions"]) or ["cut"]
    fps = int(preset["output"]["fps"])
    base = int(motion["transition_frames"])
    base = max(MIN_TRANSITION_FRAMES, min(MAX_TRANSITION_FRAMES, base))

    specs = []  # type: List[Dict]
    for index in range(len(plan.scenes) - 1):
        here, following = plan.scenes[index], plan.scenes[index + 1]
        room = int(min(here.duration, following.duration) * fps // 2)
        frames = max(MIN_TRANSITION_FRAMES, min(base, room))
        if room < MIN_TRANSITION_FRAMES:
            frames = max(1, room)
        specs.append(
            {
                "after": here.id,
                "kind": kinds[index % len(kinds)],
                "durationInFrames": int(frames),
            }
        )
    return specs


def resolve_motion_timeline(plan: EditPlan, preset: Dict) -> List[Dict]:
    """Measure the scenes, then lay them out with the transitions overlapping.

    Returns the transition specs. Called after the voice-over is measured, so
    the scene lengths it works from are the real ones.
    """
    fps = int(preset["output"]["fps"])
    resolve_timeline(plan, fps)                       # lengths, no overlap yet
    specs = transition_plan(plan, preset)
    overlaps = [spec["durationInFrames"] / float(fps) for spec in specs]
    resolve_timeline(plan, fps, overlaps)
    # A delayed voice lengthens its scene, which moves the ones after it.
    for _ in plan.scenes:
        if not place_voices(plan, float(preset["voice"]["lead_in"]), fps):
            break
        resolve_timeline(plan, fps, overlaps)
    return specs


# --------------------------------------------------------------------------
# Sound
# --------------------------------------------------------------------------

def build_narration(plan: EditPlan, preset: Dict, track, work: Path) -> Optional[Path]:
    """One normalised WAV with every spoken block at its place on the timeline.

    Unlike the FFmpeg engine, which concatenates one chunk per scene, this
    places each block at an absolute offset: the motion timeline overlaps its
    scenes, so "one chunk per scene" no longer adds up to the video.
    """
    lead_in = float(preset["voice"]["lead_in"])
    audio_cfg = preset["audio"]
    total = plan.total_duration
    blocks = []
    for scene in plan.scenes:
        block = track.by_scene(scene.id) if track else None
        if block and block["wav"]:
            blocks.append((captions.voice_origin(scene, lead_in), block["wav"]))
    if not blocks:
        return None

    inputs = ["-f", "lavfi", "-i",
              "anullsrc=r=%d:cl=mono:d=%.3f" % (voice_module.SAMPLE_RATE, total)]
    graph = []
    labels = ["[0:a]"]
    for index, (offset, wav) in enumerate(blocks, start=1):
        inputs += ["-i", str(wav)]
        graph.append("[%d:a]adelay=%d:all=1[d%d]" % (index, int(round(offset * 1000)), index))
        labels.append("[d%d]" % index)
    graph.append("%samix=inputs=%d:duration=longest:normalize=0[mix]"
                 % ("".join(labels), len(labels)))
    graph.append(
        "[mix]loudnorm=I=%.1f:TP=%.1f:LRA=%.1f,aresample=%d,"
        "apad,atrim=duration=%.6f[aout]"
        % (float(audio_cfg["loudness_lufs"]), float(audio_cfg["true_peak_dbfs"]),
           float(audio_cfg["lra"]), voice_module.SAMPLE_RATE, total)
    )
    output = Path(work) / "narration.wav"
    ffmpeg.ffmpeg(
        inputs + ["-filter_complex", ";".join(graph), "-map", "[aout]",
                  "-ac", "1", "-ar", str(voice_module.SAMPLE_RATE),
                  "-c:a", "pcm_s16le", str(output)]
    )
    return output


# Longer than this between two scenes and the video seems to have ended.
MAX_SPOKEN_GAP = 0.12


def spoken_gaps(plan: EditPlan, track, narration: Optional[Path],
                lead_in: float) -> List[Dict]:
    """The silence really heard between one scene's voice and the next.

    Read from the mixed narration, so what an engine leaves at the edges of its
    blocks counts too.
    """
    if narration is None:
        return []
    _, _, log = ffmpeg.ffmpeg(["-i", str(narration), "-af",
                               "silencedetect=noise=-42dB:d=0.02", "-f", "null", "-"],
                              check=False)
    starts = [float(value) for value in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(value) for value in re.findall(r"silence_end: ([\d.]+)", log)]
    spoken = [scene for scene in plan.scenes
              if (track.by_scene(scene.id) or {}).get("wav")]
    gaps = []
    for here, following in zip(spoken, spoken[1:]):
        begins = captions.voice_origin(following, lead_in)
        silence = max((end - start for start, end in zip(starts, ends)
                       if start <= begins + 0.03 and end >= begins - VOICE_GAP - 0.03),
                      default=0.0)
        gaps.append({"after": here.id, "before": following.id,
                     "seconds": round(silence, 3)})
    return gaps


def build_soundtrack(narration: Optional[Path], events: List[Dict], total: float,
                     work: Path, music: Optional[Dict] = None, level_db: float = 0.0,
                     mood: str = "") -> Tuple[Optional[Path], Dict]:
    """The narration with a sound under every event that makes one.

    ``mood`` is the look's version of the kit. It is synthesised by ``sfx.py``: no sample, no licence. The bed ducks
    under the voice, and a limiter keeps the sum below the export's peak. An
    optional music bed, supplied by the user, joins it before the ducking.
    """
    work = Path(work)
    cues = sfx.cue_list(events, level_db)
    report = {"cues": len(cues), "kit": "synthesised locally", "mood": mood or "house",
              "by_sound": {name: sum(1 for cue in cues if cue["sound"] == name)
                           for name in sorted({cue["sound"] for cue in cues})}}
    bed = sfx.bed(cues, total, sfx.render_kit(work.parent / ".cache" / "sfx", mood),
                  work / "sfx.wav")
    if music:
        bed = _with_music(bed, music, total, work)
        report["music"] = {key: music[key] for key in ("title", "source", "licence")}
    if bed is None:
        return narration, report
    if narration is None:
        return bed, report
    output = work / "soundtrack.wav"
    ffmpeg.ffmpeg([
        "-i", str(narration), "-i", str(bed), "-filter_complex",
        "[0:a]asplit=2[voice][key];[1:a][key]%s[duck];"
        "[voice][duck]amix=inputs=2:duration=first:normalize=0,"
        "alimiter=limit=0.84:level=0,aresample=%d[aout]" % (DUCK, voice_module.SAMPLE_RATE),
        "-map", "[aout]", "-ac", "1", "-c:a", "pcm_s16le", str(output)])
    return output, report


# Well under the voice before the ducking takes it lower still.
MUSIC_LUFS = -30.0
COVER_SNAP = 140            # how far up a cover's crop looks for a gap between lines
COVER_PAD = 34              # frame pixels left under what the cover's crop keeps


def _with_music(bed: Optional[Path], music: Dict, total: float, work: Path) -> Path:
    """Loop a local track under the whole video, with a fade at both ends."""
    output = Path(work) / "bed.wav"
    chain = ("loudnorm=I=%.1f:TP=-6:LRA=7,volume=%.1fdB,aresample=%d,"
             "atrim=duration=%.3f,afade=t=in:d=0.3,afade=t=out:st=%.3f:d=0.8"
             % (MUSIC_LUFS, float(music.get("gain_db") or 0), voice_module.SAMPLE_RATE,
                total, max(0.0, total - 0.8)))
    inputs = ["-stream_loop", "-1", "-t", "%.3f" % (total + 1), "-i", str(music["file"])]
    if bed is None:
        graph = "[0:a]%s[aout]" % chain
    else:
        inputs += ["-i", str(bed)]
        graph = ("[0:a]%s[music];[1:a][music]amix=inputs=2:duration=first:normalize=0[aout]"
                 % chain)
    ffmpeg.ffmpeg(inputs + ["-filter_complex", graph, "-map", "[aout]", "-ac", "1",
                            "-ar", str(voice_module.SAMPLE_RATE), "-c:a", "pcm_s16le",
                            str(output)])
    return output


# --------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------

class Prepared(object):
    """A plan with its voice measured, laid out and staged for Remotion."""

    def __init__(self, preset, track, transitions, cues, pops, staging, built,
                 records, sound, gaps=()):
        self.preset = preset
        self.track = track
        self.transitions = transitions
        self.cues = cues
        self.pops = pops
        self.staging = staging
        self.built = built
        self.records = records
        self.sound = sound
        self.gaps = list(gaps)


def caption_pops(plan: EditPlan, preset: Dict, track) -> List[captions.Pop]:
    config = preset["motion"]["caption"]
    return captions.build_pops(
        plan, track, float(preset["voice"]["lead_in"]), int(config["size"]),
        int(config["min_size"]), float(preset["motion"]["window"]["w"]) - 20,
        stage.TypeSetting(preset).caption_width)


def prepare(plan: EditPlan, preset: Dict, work: Path, public: Path,
            voice_engine: str, voice_dir, cache=None,
            allow_network: bool = True) -> Prepared:
    """Everything up to, and not including, drawing.

    ``public`` is a folder, or the :class:`Staging` of another plan to share.
    """
    # 1. Voice first: the measured durations decide the timeline.
    track = voice_module.synthesize_plan(plan, Path(work) / "voice",
                                         engine_name=voice_engine,
                                         voice_dir=voice_dir, cache=cache)
    # 2. Timeline, with the transitions overlapping their neighbours.
    transitions = resolve_motion_timeline(plan, preset)
    # 3. Captions on the measured audio: cues for the SRT, pops for the screen.
    cues = captions.build_cues(plan, track, float(preset["voice"]["lead_in"]),
                               max_chars=int(preset["motion"]["caption"]["max_chars"]))
    pops = caption_pops(plan, preset, track)
    # 4. The pictures the plan asks the web for. Missing ones are dropped.
    library = web_assets.Library.for_plan(plan, allow_network=allow_network)
    records = library.ensure(plan)
    # 5. The picture, then the sound of what happens in it.
    staging = public if isinstance(public, Staging) else Staging(public)
    built = build(plan, preset, transitions, pops, staging, work, library)
    built.warnings[:0] = library.warnings
    narration = build_narration(plan, preset, track, work)
    mix, sound = build_soundtrack(narration, built.rhythm["events"],
                                  plan.total_duration, work, plan.music,
                                  float(preset["motion"].get("sfx_gain_db", 0.0)),
                                  preset["motion"].get("sfx", ""))
    gaps = spoken_gaps(plan, track, narration, float(preset["voice"]["lead_in"]))
    slow = ["%s (%.2f s)" % (gap["after"], gap["seconds"]) for gap in gaps
            if gap["seconds"] > MAX_SPOKEN_GAP]
    if slow:
        built.warnings.append(
            "the voice stops for more than %.0f ms after: %s -- the picture "
            "outlasts the line, or the recording trails off: shorten the clip or say more" % (MAX_SPOKEN_GAP * 1000, ", ".join(slow)))
    if mix:
        built.props["audio"] = staging.adopt(mix, "soundtrack.wav")
    if narration:
        built.props["timeline"]["wave"] = sfx.envelope(narration, WAVE_BARS)
    return Prepared(preset, track, transitions, cues, pops, staging, built, records, sound,
                    gaps)


def cover_scene(built: MotionBuild) -> Dict:
    """The scene whose proof illustrates the cover.

    The hook's own, unless its headline lies across the picture: the cover sets
    that sentence in big type already, so the next proof is shown instead.
    """
    scenes = built.props["scenes"]
    if scenes[0].get("headline") and scenes[0]["type"] != "versus":
        for scene in scenes[1:]:
            if scene["type"] in PROOF_TYPES and not scene.get("headline"):
                return scene
    return scenes[0]


def cover_time(built: MotionBuild) -> float:
    """When the cover's picture is taken: once its payoff is on screen."""
    first = built.props["scenes"][0]
    fps = built.props["output"]["fps"]
    chosen = cover_scene(built)
    if chosen is not first:
        return (chosen["from"] + 0.75 * chosen["durationInFrames"]) / float(fps)
    if first["type"] == "versus":
        return min(first["durationInFrames"] - 4,
                   first["cutAt"] + first["cutFrames"] + 9) / float(fps)
    return min(0.6, first["durationInFrames"] / float(fps) / 2)


def frame_cover(built: MotionBuild) -> Dict:
    """Choose the part of the frame the cover shows, and size its card to it.

    A transcript is shown down to its last line, whatever that does to the
    card: the result it was run for sits there. A picture fills the width and
    ends above a sticker rather than through one.
    """
    cover, scene = built.props["cover"], cover_scene(built)
    window = scene.get("window") or built.legibility["stage"]
    now = cover_time(built) * built.props["output"]["fps"] - scene["from"]
    stuck = [item["box"] for item in scene.get("overlays", [])
             if item["at"] <= now < item["until"]]
    bottom = window["y"] + window["h"]
    if scene["type"] == "terminal":
        ink = next(entry["ink"] for entry in built.geometry if entry["scene"] == scene["id"])
        low = max([ink["y"] + ink["h"]] + [box["y"] + box["h"] for box in stuck])
        bottom = min(bottom, int(low) + COVER_PAD)
    else:
        bottom = min(bottom, window["y"]
                     + int(window["w"] * stage.cover_shape(cover["area"])))
        cut = [box["y"] for box in stuck if box["y"] < bottom < box["y"] + box["h"] + COVER_PAD]
        if cut:
            bottom = max(window["y"] + window["h"] // 3, int(min(cut)) - COVER_PAD)
    crop = {"x": int(window["x"]), "y": int(window["y"]), "w": int(window["w"]),
            "h": int(bottom - window["y"])}
    cover["card"] = stage.cover_card(cover["area"], crop["w"], crop["h"])
    return crop


def whole_lines(pixels: bytes, width: int, height: int) -> int:
    """The nearest height, going up, that does not cut through a line of text.

    Between two lines nothing changes from one row to the next. A photograph
    has no such band, and keeps its height.
    """
    quiet = 0
    for y in range(height - 1, max(1, height - COVER_SNAP), -1):
        row = pixels[y * width:(y + 1) * width]
        above = pixels[(y - 1) * width:y * width]
        moved = sum(abs(a - b) > 24 for a, b in zip(row, above))
        quiet = quiet + 1 if moved <= 2 else 0
        if quiet == 10:
            return y + 5
    return height


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------

def render_cover(built: MotionBuild, final: Path, staging: Staging, work: Path,
                 output: Path) -> None:
    """The hook in big type over the proof, as a still of its own.

    The picture is cut out of the finished video, so whatever the plan masks is
    masked here too.
    """
    crop = frame_cover(built)
    if cover_scene(built)["type"] != "terminal":
        pixels, width, height = ffmpeg.read_gray_frame(
            final, cover_time(built), (crop["x"], crop["y"], crop["w"], crop["h"]))
        crop["h"] = whole_lines(pixels, width, height)
        built.props["cover"]["card"] = stage.cover_card(
            built.props["cover"]["area"], crop["w"], crop["h"])
    proof = Path(work) / "cover-proof.png"
    ffmpeg.ffmpeg(["-ss", "%.3f" % cover_time(built), "-i", str(final), "-vf",
                   "crop=%d:%d:%d:%d" % (crop["w"], crop["h"], crop["x"], crop["y"]),
                   "-frames:v", "1", "-update", "1", str(proof)])
    built.props["cover"]["src"] = staging.adopt(proof, proof.name)
    props = Path(work) / "cover.json"
    plat.write_text(props, json.dumps(built.props, ensure_ascii=False) + "\n")
    node.run_remotion(["still", node.COVER_ID, str(output), "--props=" + str(props),
                       "--public-dir=" + str(staging.root), "--log=error"])


def _remotion_render_args(props: Path, public: Path, output: Path, crf: int,
                          draft: bool, frames: str = "") -> List[str]:
    """``frames`` draws only those, "0-99", and leaves the sound to somebody else."""
    sound = ["--muted", "--frames=" + frames] if frames else [
        "--audio-codec=aac", "--audio-bitrate=160k", "--enforce-audio-track"]
    return [
        "render",
        node.COMPOSITION_ID,
        str(output),
        "--props=" + str(props),
        "--public-dir=" + str(public),
        "--codec=h264",
        "--crf=%d" % crf,
        "--pixel-format=yuv420p",
        "--image-format=jpeg",
        "--jpeg-quality=%d" % (80 if draft else 95),
        "--timeout=120000",
        "--log=error",
    ] + sound


def finalize(source: Path, destination: Path) -> Dict:
    """Remux Remotion's output to the exact export spec, re-encoding if needed.

    Remotion already writes H.264 yuv420p at the composition's frame rate with
    an AAC track, so the normal path is a stream copy that only moves the moov
    atom to the front. The re-encode is the honest fallback for a Remotion
    build whose defaults ever drift from BRIEF.md's export spec.
    """
    ffmpeg.ffmpeg(["-i", str(source), "-c", "copy", "-movflags", "+faststart",
                   str(destination)])
    info = ffmpeg.probe(destination)
    video, audio = info.video, info.audio
    acceptable = (
        video is not None
        and audio is not None
        and info.display_size() == (EXPORT["width"], EXPORT["height"])
        and video.codec == EXPORT["video_codec"]
        and video.pix_fmt == EXPORT["pix_fmt"]
        and video.fps is not None
        and abs(video.fps - EXPORT["fps"]) <= 0.05
        and audio.codec == EXPORT["audio_codec"]
        and audio.sample_rate == EXPORT["audio_rate"]
    )
    if acceptable:
        return {"mode": "stream copy", "faststart": True}
    ffmpeg.ffmpeg(
        ["-i", str(source),
         "-c:v", "libx264", "-profile:v", "high", "-level", "4.0",
         "-preset", "medium", "-crf", "20", "-pix_fmt", EXPORT["pix_fmt"],
         "-r", str(EXPORT["fps"]), "-g", str(EXPORT["fps"] * 2)]
        + ffmpeg.cfr_flag()
        + ["-c:a", "aac", "-b:a", "160k", "-ar", str(EXPORT["audio_rate"]),
           "-ac", "2", "-movflags", "+faststart", "-y", str(destination)]
    )
    return {"mode": "re-encoded to the export spec", "faststart": True}


def write_props(plan: EditPlan, out_dir, voice_engine: str = "auto",
                voice_dir=None, brand: Optional[Dict] = None) -> Dict:
    """Props plus a public directory, without rendering. Used by the Studio.

    ``python -m democut motion-props <plan> --out <dir>`` writes exactly what
    ``--engine motion`` would pass to Remotion, so a designer can open the
    composition and steer it.
    """
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    work = plat.fresh_folder(out_dir / ".work")
    preset, _ = _preset_for(plan, brand)
    built = prepare(plan, preset, work, out_dir / "public", voice_engine, voice_dir).built
    plat.write_text(out_dir / "props.json",
                    json.dumps(built.props, indent=2, ensure_ascii=False) + "\n")
    shutil.rmtree(str(work), ignore_errors=True)
    return {"props": str(out_dir / "props.json"),
            "public": str(out_dir / "public"),
            "duration": round(plan.total_duration, 3)}


def validate_sources(plan: EditPlan) -> None:
    """Every rectangle a plan names must exist inside its source.

    The same gate the FFmpeg renderer applies, so a plan that one engine
    rejects is not quietly laid out by the other.
    """
    for scene in plan.scenes:
        for index, panel in enumerate(scene.panels):
            info = ffmpeg.probe(panel.source)
            size = info.display_size()
            if not size:
                raise MotionError("split %s panel %d has no video stream"
                                  % (scene.id, index))
            if panel.at and info.duration is not None and panel.at > info.duration:
                raise MotionError(
                    "split %s panel %d asks for a frame past the end of its "
                    "source" % (scene.id, index))
            if panel.focus and (panel.focus.x + panel.focus.w > size[0]
                                or panel.focus.y + panel.focus.h > size[1]):
                raise MotionError("split %s panel %d focus exceeds displayed "
                                  "bounds" % (scene.id, index))
            for mask in panel.masks:
                if mask.x + mask.w > size[0] or mask.y + mask.h > size[1]:
                    raise MotionError("split %s panel %d mask exceeds displayed "
                                      "bounds" % (scene.id, index))
        if scene.type not in ("capture", "artifact"):
            continue
        info = ffmpeg.probe(scene.source)
        size = info.display_size()
        if not size:
            raise MotionError("%s %s has no video stream" % (scene.type, scene.id))
        if scene.type == "capture":
            if info.duration is None or scene.end > info.duration + 1.0 / 30:
                raise MotionError("capture %s range exceeds media duration"
                                  % scene.id)
        rectangles = list(scene.masks)
        rectangles += [rect for rect in (scene.zoom, scene.focus) if rect]
        for rect in rectangles:
            if rect.x + rect.w > size[0] or rect.y + rect.h > size[1]:
                raise MotionError("%s %s rectangle exceeds displayed bounds"
                                  % (scene.type, scene.id))
        for click in scene.clicks:
            if click.x > size[0] or click.y > size[1]:
                raise MotionError("capture %s click falls outside the picture"
                                  % scene.id)


def _preset_for(plan: EditPlan, brand: Optional[Dict]) -> Tuple[Dict, List[str]]:
    preset, notices = render_module.preset_for(plan, brand)
    if "motion" not in preset:
        raise MotionError(
            "preset %r has no `motion` section: the motion engine needs one, "
            "or render with `--engine ffmpeg`" % plan.preset
        )
    return preset, notices


def render(plan: EditPlan, out_dir, voice_engine: str = "auto", voice_dir=None,
           keep_work: bool = False, crf: int = 20, draft: bool = False,
           use_cache: bool = True, allow_network: bool = True,
           brand: Optional[Dict] = None, share_end: bool = False, cache_dir=None
           ) -> render_module.RenderResult:
    """Render a validated plan with Remotion into a postable folder.

    With ``share_end`` everything after the opening is drawn once for all the
    versions of a video that only open differently: see :mod:`democut.openings`.
    ``cache_dir`` is where they share it, instead of a folder in ``out_dir``.
    """
    out_dir = Path(out_dir).resolve()
    inputs = [scene.source for scene in plan.scenes if scene.source]
    inputs += [panel.source for scene in plan.scenes for panel in scene.panels]
    if plan.path:
        inputs.append(plan.path)
    narration_dir = voice_dir or plan.voice_dir
    if narration_dir and Path(narration_dir).is_dir():
        inputs.extend(Path(narration_dir).iterdir())
    pictures = web_assets.Library.for_plan(plan, allow_network=False).root
    if pictures.is_dir():
        inputs.extend(pictures.iterdir())
    inputs += [path for path in (plan.voice_file, (plan.music or {}).get("file")) if path]
    plat.protect_inputs(inputs, out_dir)
    if plan.music and not Path(plan.music["file"]).is_file():
        raise MotionError("music file not found: %s" % plan.music["file"])

    missing = assets.missing_fonts()
    if missing:
        raise MotionError(
            "bundled fonts missing: %s -- reinstall the package" % ", ".join(missing)
        )
    validate_sources(plan)
    status = node.describe()
    if not status["available"]:
        raise MotionError(
            "the motion engine needs Node and Remotion: %s. Render with "
            "`--engine ffmpeg` to use the filter-based renderer instead."
            % status["reason"]
        )

    if brand:
        render_module._apply_brand_defaults(plan, brand)
    preset, notices = _preset_for(plan, brand)

    out_dir.mkdir(parents=True, exist_ok=True)
    work = plat.fresh_folder(out_dir / ".work")
    result = render_module.RenderResult(out_dir)
    render_cache = cache_module.RenderCache(
        Path(cache_dir or out_dir / ".cache") if use_cache else None, enabled=use_cache)

    activity.stage(0.03, 0.2, "voice, layout and sound")
    ready = prepare(plan, preset, work, work / "public", voice_engine, voice_dir,
                    cache=render_cache, allow_network=allow_network)
    built, track, cues = ready.built, ready.track, ready.cues
    result.warnings.extend(track.warnings)
    total = plan.total_duration
    shortest, longest = lengths.WINDOWS[plan.length]
    if not shortest <= total <= longest:
        result.warnings.append(
            "the timeline runs %.2fs, outside the %.0f-%.0fs export window; "
            "transitions overlap %.2fs of it -- adjust a scene's min_duration"
            % (total, shortest, longest,
               sum(plan.overlaps))
        )
    captions.write_srt(cues, out_dir / "captions.srt")
    result.warnings.extend(built.warnings)
    props_path = work / "props.json"
    plat.write_text(props_path,
                    json.dumps(built.props, indent=2, ensure_ascii=False) + "\n")

    # Remotion renders; FFmpeg guarantees the container spec.
    intermediate = work / "motion.mp4"
    activity.stage(0.2, 0.9, "drawing frames")
    public = ready.staging.root

    def draw(props: Path, output: Path, frames: str = "") -> None:
        node.run_remotion(_remotion_render_args(props, public, output, crf, draft, frames))

    reused = None
    if share_end and openings.joint(built.props):
        reused = openings.draw(built.props, public, work, intermediate, draw, render_cache,
                               [crf, draft])
    else:
        draw(props_path, intermediate)
    if not intermediate.is_file():
        raise MotionError("Remotion reported success but wrote no file")
    final = out_dir / "final.mp4"
    if final.exists():
        final.unlink()
    activity.stage(0.9, 0.95, "encoding")
    container = finalize(intermediate, final)

    # The deliverables that do not come out of Remotion.
    activity.stage(0.95, 1.0, "cover, contact sheet and post")
    render_cover(built, final, ready.staging, work, out_dir / "cover.png")
    sheet_source = next(
        (scene.source for scene in plan.scenes if scene.type == "capture"), None
    )
    sheet_info = render_module.render_contact_sheet(
        sheet_source or final, out_dir / "contact-sheet.jpg"
    )
    post.write(plan, out_dir / "post.md", cues, ready.records, track)

    resolved = plan.to_dict()
    resolved["rendered_with"] = {
        "engine": "motion",
        "preset": plan.preset,
        "voice": track.to_dict(),
        "platform": plat.describe(),
        "ffmpeg": ffmpeg.ffmpeg_bin(),
        "node": status["node_version"],
        "remotion": status["remotion"],
        "container": container,
    }
    plat.write_text(out_dir / "edit-plan.json",
                    json.dumps(resolved, indent=2, ensure_ascii=False) + "\n")

    result.report = {
        "engine": "motion",
        "transitions": ready.transitions,
        "geometry": built.geometry,
        "legibility": built.legibility,
        "rhythm": built.rhythm,
        "layout": built.layout,
        "overlays": built.overlays,
        "cover": {"safe_margin": stage.COVER_MARGIN,
                  "elements": stage.cover_elements(built.props["cover"])},
        "web_assets": ready.records,
        "sfx": ready.sound,
        "cues": [cue.to_dict() for cue in cues],
        "caption_word_timings": track.word_timings(),
        "spoken_gaps": ready.gaps,
        "voice": track.to_dict(),
        "contact_sheet": sheet_info,
        "total_duration": round(plan.total_duration, 3),
        "warnings": result.warnings,
        "style": {"knobs": style_module.complete(plan.style, plan.preset),
                  "chosen": plan.style, "notices": notices},
        "cache": render_cache.to_dict(),
        # Whether the end was drawn for another opening. None: drawn whole, here.
        "end_reused": reused,
        "container": container,
        "remotion": status["remotion"],
    }
    payload = json.dumps(result.report, indent=2, ensure_ascii=False) + "\n"
    plat.write_text(work / "render-report.json", payload)
    plat.write_text(out_dir / "render-report.json", payload)

    if not keep_work:
        shutil.rmtree(str(work), ignore_errors=True)
    return result
