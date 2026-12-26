"""Export side-by-side hook / proof / end sheets for a human to judge.

    python tools/make_review_sheets.py     (Windows: py tools\\make_review_sheets.py)

DemoCut's QA can say the frames carry picture, that the type clears the
legibility floor and that the proof fills the frame. It cannot say whether the
video is any good. This writes one sheet per export, each showing the three
frames QA inspected side by side with their timecodes, so a person can look at
all four demos in four images.

Reads the ``qa-frames`` directory each export already contains, so it never
re-renders anything and never touches a rush.

Three kinds of sheet:

* ``<name>-hook-proof-end.jpg`` -- the three frames QA inspected, large enough
  to read the type on.
* ``<name>-motion.jpg`` -- the hook, then seven frames spread evenly over the
  rest, at the 360 px a phone shows. A still cannot show motion, but eight of
  them side by side show whether the frame actually changes.
* ``brand-board.png`` -- palette, type, wordmark and components on one sheet,
  drawn by the very components the videos use. Needs the motion engine.

Output (git-ignored):
    exports/review/<name>-hook-proof-end.jpg
    exports/review/<name>-motion.jpg
    exports/review/all-demos.jpg
    exports/review/brand-board.png
    exports/review/index.md
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from democut import assets, ffmpeg, node, presets, sfx, stage, theme, web_assets  # noqa: E402
from democut import platform_support as plat  # noqa: E402
from democut.plan import EditPlan  # noqa: E402
from democut.render import TextPool, drawbox, drawtext, hex_to_ffmpeg  # noqa: E402

# Each export, in the order a reviewer should see them.
EXPORTS = (
    ("self", "DemoCut se pr\u00e9sente", REPO_ROOT / "out"),
    ("app-capture", "Capture d'app", REPO_ROOT / "exports" / "app-capture"),
    ("claude-skill", "Skill Claude", REPO_ROOT / "exports" / "claude-skill"),
    ("cli", "CLI", REPO_ROOT / "exports" / "cli"),
)
FRAMES = ("hook", "proof", "end")

CELL_W, CELL_H = 520, 924      # a 1080x1920 frame at a reviewable size
GAP = 18
HEADER = 176
BACKGROUND = theme.PALETTE["ink"]
INK = theme.PALETTE["paper"]
MUTED = theme.PALETTE["grey_400"]
ACCENT = theme.PALETTE["volt"]

REVIEW_DIR = REPO_ROOT / "exports" / "review"

# The motion sheet: eight moments in one strip, at phone size.
MOTION_FRAMES = 8
MOTION_COLUMNS = 8
MOTION_CELL_W, MOTION_CELL_H = 360, 640
HOOK_MOMENT = 0.5

BOARD_FRAME = 75
BOARD_EMOJI = ("feu", "mind-blown", "eclair", "yeux", "clap")


def _frame_times(out_dir: Path):
    """The exact moments QA sampled, straight out of its own report."""
    qa_path = out_dir / "qa.json"
    if not qa_path.is_file():
        return {}
    report = json.loads(qa_path.read_text(encoding="utf-8"))
    for check in report.get("checks", []):
        if check["check"] != "frames":
            continue
        return {name: check["data"][name]["time"]
                for name in FRAMES if name in check.get("data", {})}
    return {}


def _sheet(name: str, title: str, out_dir: Path, work: Path) -> Path:
    frames = [out_dir / "qa-frames" / ("%s.png" % part) for part in FRAMES]
    missing = [str(path) for path in frames if not path.is_file()]
    if missing:
        raise SystemExit(
            "missing QA frames: %s\nRun `python -m democut qa %s/final.mp4` first."
            % (", ".join(missing), out_dir)
        )
    times = _frame_times(out_dir)
    status = "?"
    qa_path = out_dir / "qa.json"
    if qa_path.is_file():
        status = json.loads(qa_path.read_text(encoding="utf-8"))["status"]

    width = 3 * CELL_W + 4 * GAP
    height = HEADER + CELL_H + 2 * GAP
    pool = TextPool(work)
    fonts_rel = assets.stage_fonts(work)
    display = fonts_rel + "/" + assets.FONT_ROLES["display"]
    mono = fonts_rel + "/" + assets.FONT_ROLES["mono_bold"]

    overlay = [drawbox(0, HEADER - 2, width, 2, hex_to_ffmpeg(ACCENT))]
    overlay.append(
        drawtext(pool, title, display, 60, hex_to_ffmpeg(INK), "36", "24")
    )
    overlay.append(
        drawtext(pool, "%s -- QA %s" % (out_dir.name, status), mono, 26,
                 hex_to_ffmpeg(MUTED), "36", "96")
    )
    for index, part in enumerate(FRAMES):
        label = part.upper()
        if part in times:
            label = "%s  %.2fs" % (label, times[part])
        overlay.append(
            drawtext(pool, label, mono, 28, hex_to_ffmpeg(ACCENT),
                     str(GAP + index * (CELL_W + GAP) + 4), str(HEADER - 40))
        )

    graph = []
    for index in range(3):
        graph.append("[%d:v]scale=%d:%d:flags=lanczos,setsar=1[c%d]"
                     % (index + 1, CELL_W, CELL_H, index))
    graph.append("[0:v]" + ",".join(overlay) + "[bg]")
    previous = "[bg]"
    for index in range(3):
        label = "[s%d]" % index
        graph.append("%s[c%d]overlay=x=%d:y=%d%s"
                     % (previous, index, GAP + index * (CELL_W + GAP),
                        HEADER + GAP, label))
        previous = label

    output = REVIEW_DIR / ("%s-hook-proof-end.jpg" % name)
    args = ["-f", "lavfi",
            "-i", "color=c=%s:s=%dx%d:d=1" % (hex_to_ffmpeg(BACKGROUND), width, height)]
    for path in frames:
        args += ["-i", str(path)]
    args += ["-filter_complex", ";".join(graph), "-map", previous,
             "-frames:v", "1", "-update", "1", "-q:v", "3",
             str(output.resolve())]
    ffmpeg.ffmpeg(args, cwd=work)
    return output


def _motion_sheet(name: str, title: str, out_dir: Path, work: Path) -> Path:
    """Eight frames spread over the video: does this thing actually move?

    Sampled from the finished MP4 rather than from the composition, so what is
    judged is the delivered pixels, transitions and encode included.
    """
    video = out_dir / "final.mp4"
    duration = ffmpeg.probe(video).duration or 0.0
    if duration <= 0:
        raise SystemExit("%s has no duration" % video)
    # The hook has its own cut inside its first second and a half, so its first
    # half gets a frame of its own; the other seven share what follows.
    times = [HOOK_MOMENT] + [1.0 + (duration - 1.0) * index / (MOTION_FRAMES - 0.5)
                             for index in range(MOTION_FRAMES - 1)]

    rows = (MOTION_FRAMES + MOTION_COLUMNS - 1) // MOTION_COLUMNS
    width = MOTION_COLUMNS * MOTION_CELL_W + (MOTION_COLUMNS + 1) * GAP
    height = HEADER + rows * (MOTION_CELL_H + 24) + GAP

    pool = TextPool(work)
    fonts_rel = assets.stage_fonts(work)
    display = fonts_rel + "/" + assets.FONT_ROLES["display"]
    mono = fonts_rel + "/" + assets.FONT_ROLES["mono_bold"]

    overlay = [drawbox(0, HEADER - 2, width, 2, hex_to_ffmpeg(ACCENT))]
    overlay.append(drawtext(pool, title, display, 60, hex_to_ffmpeg(INK),
                            "36", "24"))
    overlay.append(
        drawtext(pool, "%s -- %.2fs, the hook and %d moments after it"
                 % (out_dir.name, duration, MOTION_FRAMES - 1), mono, 26,
                 hex_to_ffmpeg(MUTED), "36", "96")
    )
    for index, time in enumerate(times):
        column, row = index % MOTION_COLUMNS, index // MOTION_COLUMNS
        overlay.append(
            drawtext(pool, "%.2fs" % time, mono, 24, hex_to_ffmpeg(ACCENT),
                     str(GAP + column * (MOTION_CELL_W + GAP) + 4),
                     str(HEADER + row * (MOTION_CELL_H + 24) + MOTION_CELL_H + 2))
        )

    args = ["-f", "lavfi",
            "-i", "color=c=%s:s=%dx%d:d=1"
                  % (hex_to_ffmpeg(BACKGROUND), width, height)]
    for time in times:
        args += ["-ss", "%.3f" % time, "-i", str(video)]
    graph = []
    for index in range(MOTION_FRAMES):
        # setpts first: a seeked input keeps the timestamps it was seeked to,
        # and overlay would then never find a frame to composite.
        graph.append("[%d:v]setpts=PTS-STARTPTS,scale=%d:%d:flags=lanczos,"
                     "setsar=1[c%d]"
                     % (index + 1, MOTION_CELL_W, MOTION_CELL_H, index))
    graph.append("[0:v]" + ",".join(overlay) + "[bg]")
    previous = "[bg]"
    for index in range(MOTION_FRAMES):
        column, row = index % MOTION_COLUMNS, index // MOTION_COLUMNS
        label = "[s%d]" % index
        graph.append("%s[c%d]overlay=x=%d:y=%d%s"
                     % (previous, index, GAP + column * (MOTION_CELL_W + GAP),
                        HEADER + row * (MOTION_CELL_H + 24), label))
        previous = label

    output = REVIEW_DIR / ("%s-motion.jpg" % name)
    args += ["-filter_complex", ";".join(graph), "-map", previous,
             "-frames:v", "1", "-update", "1", "-q:v", "3",
             str(output.resolve())]
    ffmpeg.ffmpeg(args, cwd=work)
    return output


def _combined(sheets, work: Path) -> Path:
    """All four strips stacked, so one image answers 'is this postable?'."""
    output = REVIEW_DIR / "all-demos.jpg"
    args = []
    for sheet in sheets:
        args += ["-i", str(sheet)]
    inputs = "".join("[%d:v]" % index for index in range(len(sheets)))
    args += ["-filter_complex", "%svstack=inputs=%d[out]" % (inputs, len(sheets)),
             "-map", "[out]", "-frames:v", "1", "-update", "1", "-q:v", "4",
             str(output.resolve())]
    ffmpeg.ffmpeg(args, cwd=work)
    return output


def _brand_board(work: Path) -> Path:
    """The identity on one sheet, from the ``BrandBoard`` composition."""
    public = work / "public"
    (public / "emoji").mkdir(parents=True)
    assets.stage_fonts(public)
    emoji = []
    for name in BOARD_EMOJI:
        record = web_assets.bundled_emoji(web_assets.EMOJI[name])
        shutil.copyfile(str(assets.EMOJI_DIR / record["file"]),
                        str(public / "emoji" / record["file"]))
        emoji.append("emoji/" + record["file"])

    # The demo's own licensed picture, when it has been fetched already.
    photo = None
    plan = EditPlan.load(str(REPO_ROOT / "demo" / "edit-plan.json"))
    library = web_assets.Library.for_plan(plan, allow_network=False)
    for request in web_assets.requests_of(plan):
        record = library.cached(request) if request["kind"] == "image" else None
        if record:
            source = library.path(record)
            shutil.copyfile(str(source), str(public / ("photo" + source.suffix)))
            photo = {"src": "photo" + source.suffix,
                     "credit": "%s, %s" % (record["author"], record["licence"])}
            break

    voice = work / "voice.wav"
    ffmpeg.ffmpeg(["-i", str((EXPORTS[0][2] / "final.mp4").resolve()), "-vn", "-ac", "1",
                   "-ar", str(sfx.RATE), "-c:a", "pcm_s16le", str(voice.resolve())])
    props = work / "board.json"
    plat.write_text(props, json.dumps({
        "theme": stage.theme_of(presets.load("democut")), "emoji": emoji,
        "photo": photo, "wave": sfx.envelope(voice, 110)}, ensure_ascii=False))
    output = REVIEW_DIR / "brand-board.png"
    node.run_remotion(["still", "BrandBoard", str(output.resolve()),
                       "--frame=%d" % BOARD_FRAME, "--props=" + str(props.resolve()),
                       "--public-dir=" + str(public.resolve()), "--log=error"])
    return output


def main() -> int:
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    work = REPO_ROOT / ".make_review_sheets_work"
    shutil.rmtree(str(work), ignore_errors=True)
    work.mkdir()
    strips = []
    try:
        for name, title, out_dir in EXPORTS:
            if not (out_dir / "final.mp4").is_file():
                raise SystemExit("no export at %s -- render it first" % out_dir)
            sheet = _sheet(name, title, out_dir, work)
            size = ffmpeg.probe(sheet).display_size()
            print("sheet  -> %s (%dx%d)" % (sheet, size[0], size[1]))
            motion = _motion_sheet(name, title, out_dir, work)
            strips.append(motion)
            print("motion -> %s" % motion)
        combined = _combined(strips, work)
        print("sheet  -> %s" % combined)
        status = node.describe()
        if status["available"]:
            print("board  -> %s" % _brand_board(work))
        else:
            print("no brand board: %s" % status["reason"])
    finally:
        shutil.rmtree(str(work), ignore_errors=True)

    lines = [
        "# Review sheets",
        "",
        "Each sheet shows the three frames QA inspected -- hook, proof, end --",
        "side by side, with the moment each was taken. Judge the videos, not",
        "the checks: QA can only say the frames carry picture, that the type",
        "clears the legibility floor and that the proof fills the frame.",
        "",
        "Regenerate with `python tools/make_review_sheets.py`.",
        "",
    ]
    for name, title, out_dir in EXPORTS:
        qa_path = out_dir / "qa.json"
        status = (json.loads(qa_path.read_text(encoding="utf-8"))["status"]
                  if qa_path.is_file() else "unknown")
        lines.append("- **%s** (`%s`, QA %s): `%s-hook-proof-end.jpg`, "
                     "`%s-motion.jpg`"
                     % (title, out_dir.relative_to(REPO_ROOT), status, name,
                        name))
    lines += ["",
              "All four motion strips stacked: `all-demos.jpg`.",
              "The identity on one sheet: `brand-board.png`.",
              "",
              "A motion strip is the hook, then seven frames spread evenly "
              "over the rest of the video, at the 360 px a phone shows. It is "
              "the quickest way to see whether the picture is really moving.",
              ""]
    plat.write_text(REVIEW_DIR / "index.md", "\n".join(lines))
    print("index -> %s" % (REVIEW_DIR / "index.md"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
