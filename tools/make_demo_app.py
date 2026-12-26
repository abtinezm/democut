"""Regenerate the synthetic "app" rush for the app-capture example.

    python tools/make_demo_app.py        (Windows: py tools\\make_demo_app.py)

BRIEF.md's subject type 1 is a screen capture of a web/desktop app. No real
app and no screen recorder exist on this machine, so this is the "petit
outil local" BRIEF.md allows: a small fake task-list UI, entirely drawn by
FFmpeg (no browser, no screenshot), stamped as synthetic. The interface is an
ASS script rendered by libass, because that is the one drawing surface every
FFmpeg build here has that does rounded shapes, soft shadows and movement.

The pixel layout below is the contract with
``examples/app-capture/edit-plan.json``: its ``focus``, ``masks`` and
``clicks`` are these constants and timings.

Output (git-ignored, reproducible from this one command):
    rushes/app-session.mp4
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import List, Tuple

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from democut import assets, ffmpeg  # noqa: E402

# A desktop-sized window, like a real recording. The task column is narrow
# enough that cropping to it fills a vertical frame at a readable size.
WIDTH, HEIGHT = 1920, 1200
FPS = 30
DURATION = 11.0

BACKGROUND = "#F3F5F9"
SURFACE = "#FFFFFF"
BORDER = "#DDE2EA"
SKELETON = "#E6EAF1"
INK = "#131820"
MUTED = "#69748A"
ACCENT = "#2F6BFF"
ACCENT_SOFT = "#E8EFFF"
DONE = "#17995A"
DONE_SOFT = "#E9F8F0"
STAMP_BOX = "#2A1E12"
STAMP_TEXT = "#FFD166"

SIDEBAR_W = 380
TOPBAR_H = 96
LIST_X, LIST_W = 420, 640
PANEL_X, PANEL_W = 1100, 780
UI_SIZE = 44            # task text, the thing the proof has to make readable
TEXT_X = LIST_X + 96

# The fake account chip in the top bar, the mask target: it names a person who
# does not exist, and the mask hides it anyway, the same way a real recording
# would have to.
BADGE = {"x": 700, "y": 20, "w": 360, "h": 56}
INPUT_FIELD = {"x": LIST_X, "y": 204, "w": LIST_W, "h": 92}
ADD_BUTTON = {"x": 912, "y": 216, "w": 136, "h": 68}
ROWS_Y, ROW_H, ROW_PITCH = 326, 98, 112

# The rectangles examples/app-capture/edit-plan.json focuses on.
# Their edges fall between two rows, so the ring drawn on them crosses nothing.
FOCUS_ENTRY = {"x": LIST_X - 10, "y": 10, "w": LIST_W + 20, "h": 533}
FOCUS_LIST = {"x": LIST_X - 10, "y": 192, "w": LIST_W + 20, "h": 575}

# What happens, in rush seconds. The plan's clicks land on these.
T_FOCUS = 1.1
T_TYPE = (1.35, 2.75)
T_ADD = 3.1
T_TICK = 6.0

NEW_TASK = "Écrire la démo DemoCut"
TASKS = ("Revoir le brief", "Choisir les timecodes", "Préparer la voix",
         "Relire les sous-titres", "Exporter la vidéo", "Poster la vidéo")

RUSH = REPO_ROOT / "rushes" / "app-session.mp4"

# libass sizes a font by its line height; Barlow's is 1.2 em.
EM = 1.2


def ass_colour(value: str) -> str:
    red, green, blue = value[1:3], value[3:5], value[5:7]
    return "&H%s%s%s&" % (blue, green, red)


def timestamp(seconds: float) -> str:
    centis = int(round(max(0.0, seconds) * 100))
    return "%d:%02d:%02d.%02d" % (centis // 360000, centis // 6000 % 60,
                                  centis // 100 % 60, centis % 100)


def rounded(width: float, height: float, radius: float) -> str:
    """An ASS drawing of a rounded rectangle at the origin."""
    w, h, r = float(width), float(height), float(min(radius, width / 2, height / 2))
    k = r * 0.4477          # distance from the corner to the Bezier handles
    return (
        "m {r:.1f} 0 l {wr:.1f} 0 b {wk:.1f} 0 {w:.1f} {k:.1f} {w:.1f} {r:.1f} "
        "l {w:.1f} {hr:.1f} b {w:.1f} {hk:.1f} {wk:.1f} {h:.1f} {wr:.1f} {h:.1f} "
        "l {r:.1f} {h:.1f} b {k:.1f} {h:.1f} 0 {hk:.1f} 0 {hr:.1f} "
        "l 0 {r:.1f} b 0 {k:.1f} {k:.1f} 0 {r:.1f} 0"
    ).format(w=w, h=h, r=r, k=k, wr=w - r, hr=h - r, wk=w - k, hk=h - k)


class Screen(object):
    """Collects the ASS events that draw the interface, back to front."""

    def __init__(self) -> None:
        self.events = []  # type: List[str]

    def add(self, tags: str, body: str, start: float = 0.0,
            end: float = DURATION) -> None:
        self.events.append(
            "Dialogue: %d,%s,%s,Base,,0,0,0,,{%s}%s"
            % (len(self.events), timestamp(start), timestamp(end), tags, body)
        )

    def box(self, x, y, w, h, colour: str, radius: float = 0,
            border: str = "", shadow: bool = False, start: float = 0.0,
            end: float = DURATION, place: str = "", extra: str = "") -> None:
        place = place or "\\pos(%d,%d)" % (x, y)
        if shadow:
            self.add("\\an7%s\\p1\\bord0\\blur14\\1c%s\\1a&HE4&%s"
                     % (place, ass_colour("#1B2A4A"), extra),
                     rounded(w, h + 10, radius), start, end)
        edge = ("\\bord2\\3c%s" % ass_colour(border)) if border else "\\bord0"
        self.add("\\an7%s\\p1%s\\1c%s%s" % (place, edge, ass_colour(colour), extra),
                 rounded(w, h, radius), start, end)

    def text(self, x, y, text: str, size: int, colour: str, bold: bool = False,
             anchor: int = 4, start: float = 0.0, end: float = DURATION,
             place: str = "", extra: str = "") -> None:
        """Text whose vertical middle sits on ``y``."""
        self.add("\\an%d%s\\fs%.1f\\b%d\\1c%s%s"
                 % (anchor, place or "\\pos(%d,%d)" % (x, y), size * EM,
                    1 if bold else 0, ass_colour(colour), extra),
                 text, start, end)


def main() -> int:
    work = REPO_ROOT / ".make_demo_app_work"
    work.mkdir(exist_ok=True)
    try:
        _render(work)
    finally:
        shutil.rmtree(str(work), ignore_errors=True)
    info = ffmpeg.probe(RUSH, exact_duration=True)
    size = info.display_size()
    print("rush -> %s (%dx%d, %.2fs)" % (RUSH, size[0], size[1], info.duration))
    return 0


def draw_shell(screen: Screen) -> None:
    """The parts of the window that never change."""
    screen.box(0, 0, SIDEBAR_W, HEIGHT, SURFACE)
    screen.box(SIDEBAR_W - 2, 0, 2, HEIGHT, BORDER)
    screen.box(SIDEBAR_W, 0, WIDTH - SIDEBAR_W, TOPBAR_H, SURFACE)
    screen.box(SIDEBAR_W, TOPBAR_H - 2, WIDTH - SIDEBAR_W, 2, BORDER)

    screen.box(32, 26, 44, 44, ACCENT, radius=13)
    screen.box(44, 46, 20, 5, SURFACE, radius=2)
    screen.box(44, 37, 20, 5, SURFACE, radius=2)
    screen.text(92, 48, "Flowly", 38, INK, bold=True)
    for index, label in enumerate(("Aujourd'hui", "Projets", "Équipe", "Paramètres")):
        y = 140 + index * 72
        if index == 0:
            screen.box(20, y, SIDEBAR_W - 42, 60, ACCENT_SOFT, radius=14)
        screen.box(42, y + 20, 20, 20, ACCENT if index == 0 else BORDER, radius=6)
        screen.text(82, y + 30, label, 32, ACCENT if index == 0 else MUTED,
                    bold=index == 0)

    # Placeholder content, on purpose: a fake app should not show fake data.
    screen.box(PANEL_X, 136, PANEL_W, 480, SURFACE, radius=24, border=BORDER, shadow=True)
    screen.text(PANEL_X + 40, 190, "Détail de la tâche", 36, INK, bold=True)
    for index, width in enumerate((700, 640, 672, 420)):
        screen.box(PANEL_X + 40, 246 + index * 46, width, 20, SKELETON, radius=10)
    for index in range(3):
        screen.box(PANEL_X + 40 + index * 238, 462, 222, 114, SKELETON, radius=16)
    screen.box(PANEL_X, 652, PANEL_W, 440, SURFACE, radius=24, border=BORDER, shadow=True)
    screen.text(PANEL_X + 40, 706, "Notes", 36, INK, bold=True)
    for index, width in enumerate((690, 610, 700, 560, 650, 300)):
        screen.box(PANEL_X + 40, 762 + index * 46, width, 20, SKELETON, radius=10)

    # The fake account chip -- this is what the mask in the edit plan covers.
    screen.box(BADGE["x"], BADGE["y"], BADGE["w"], BADGE["h"], ACCENT_SOFT, radius=28)
    screen.box(BADGE["x"] + 8, BADGE["y"] + 8, 40, 40, ACCENT, radius=20)
    screen.text(BADGE["x"] + 60, BADGE["y"] + 28, "alex.martin@example.com", 25, INK)


def draw_header(screen: Screen) -> None:
    screen.text(LIST_X, 152, "Aujourd'hui", 58, INK, bold=True)
    spans = ((0.0, T_ADD + 0.1, 0, len(TASKS)),
             (T_ADD + 0.1, T_TICK + 0.1, 0, len(TASKS) + 1),
             (T_TICK + 0.1, DURATION, 1, len(TASKS) + 1))
    for start, end, done, total in spans:
        screen.box(LIST_X + LIST_W - 168, 126, 168, 52,
                   DONE_SOFT if done else SKELETON, radius=26, start=start, end=end)
        screen.text(LIST_X + LIST_W - 84, 152, "%d sur %d" % (done, total), 30,
                    DONE if done else MUTED, bold=True, anchor=5,
                    start=start, end=end)


def draw_input(screen: Screen) -> None:
    field, button = INPUT_FIELD, ADD_BUTTON
    middle = field["y"] + field["h"] // 2
    screen.box(field["x"], field["y"], field["w"], field["h"], SURFACE,
               radius=20, border=BORDER, shadow=True)
    screen.box(field["x"], field["y"], field["w"], field["h"], SURFACE,
               radius=20, border=ACCENT, start=T_FOCUS, end=T_ADD + 0.25)
    screen.text(field["x"] + 28, middle, "Nouvelle tâche", 40, MUTED, end=T_FOCUS + 0.1)
    screen.text(field["x"] + 28, middle, "Nouvelle tâche", 40, MUTED, start=T_ADD + 0.1)

    caret = "{\\1c%s}|" % ass_colour(ACCENT)
    screen.text(field["x"] + 24, middle, caret, 40, INK,
                start=T_FOCUS + 0.1, end=T_TYPE[0])
    step = (T_TYPE[1] - T_TYPE[0]) / len(NEW_TASK)
    for index in range(1, len(NEW_TASK) + 1):
        last = index == len(NEW_TASK)
        start = T_TYPE[0] + (index - 1) * step
        screen.text(field["x"] + 28, middle, NEW_TASK[:index] + caret, 40, INK,
                    start=start, end=T_ADD + 0.1 if last else start + step)

    centre = (button["x"] + button["w"] // 2, button["y"] + button["h"] // 2)
    press = "\\t(%d,%d,\\fscx92\\fscy92)\\t(%d,%d,\\fscx100\\fscy100)" % (
        T_ADD * 1000 - 60, T_ADD * 1000, T_ADD * 1000, T_ADD * 1000 + 160)
    screen.add("\\an5\\pos(%d,%d)\\p1\\bord0\\1c%s%s"
               % (centre[0], centre[1], ass_colour(ACCENT), press),
               rounded(button["w"], button["h"], 16))
    screen.text(centre[0], centre[1], "Ajouter", 32, SURFACE, bold=True,
                anchor=5, extra=press)


def draw_row(screen: Screen, text: str, index: int, colour: str = INK,
             background: str = SURFACE, border: str = BORDER,
             start: float = 0.0, end: float = DURATION,
             slide: Tuple[int, float] = (0, 0.0), fade: str = "") -> None:
    """One task. ``slide`` is (pixels, rush second) of a downward move."""
    y = ROWS_Y + index * ROW_PITCH
    distance, at = slide

    def place(px: int, py: int) -> str:
        if not distance:
            return "\\pos(%d,%d)" % (px, py)
        begin = int((at - start) * 1000)
        return "\\move(%d,%d,%d,%d,%d,%d)" % (px, py, px, py + distance,
                                              max(0, begin), begin + 260)

    screen.box(0, 0, LIST_W, ROW_H, background, radius=20, border=border,
               shadow=True, start=start, end=end, place=place(LIST_X, y), extra=fade)
    screen.box(0, 0, 40, 40, SURFACE, radius=12, border="#B9C2D0", start=start,
               end=end, place=place(LIST_X + 30, y + 29), extra=fade)
    screen.text(0, 0, text, UI_SIZE, colour, start=start, end=end,
                place=place(TEXT_X, y + ROW_H // 2), extra=fade)


def draw_list(screen: Screen) -> None:
    for index, text in enumerate(TASKS):
        draw_row(screen, text, index, slide=(ROW_PITCH, T_ADD))

    # The new task drops in, then gets ticked.
    y = ROWS_Y + ROW_H // 2
    draw_row(screen, NEW_TASK, 0, background=ACCENT_SOFT, border=ACCENT,
             start=T_ADD + 0.12, end=T_TICK, fade="\\fad(180,0)")
    draw_row(screen, NEW_TASK, 0, background=DONE_SOFT, border=DONE,
             colour=DONE, start=T_TICK)
    pop = "\\fscx40\\fscy40\\t(0,140,\\fscx118\\fscy118)\\t(140,240,\\fscx100\\fscy100)"
    screen.add("\\an5\\pos(%d,%d)\\p1\\bord0\\1c%s%s"
               % (LIST_X + 50, y, ass_colour(DONE), pop),
               rounded(46, 46, 14), start=T_TICK)
    screen.add("\\an5\\pos(%d,%d)\\p1\\bord0\\1c%s%s"
               % (LIST_X + 50, y, ass_colour(SURFACE), pop),
               "m 0 11 l 4 7 l 10 13 l 22 0 l 26 4 l 10 21", start=T_TICK)


def build_script() -> str:
    screen = Screen()
    draw_shell(screen)
    draw_header(screen)
    draw_input(screen)
    draw_list(screen)
    screen.box(WIDTH - 486, HEIGHT - 62, 456, 42, STAMP_BOX, radius=21)
    screen.text(WIDTH - 258, HEIGHT - 41, "DÉMO SYNTHÉTIQUE - PAS UNE VRAIE APP",
                22, STAMP_TEXT, anchor=5)
    return "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            "PlayResX: %d" % WIDTH,
            "PlayResY: %d" % HEIGHT,
            "WrapStyle: 2",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding",
            "Style: Base,Barlow,40,&H00000000,&H00000000,&H00000000,&H00000000,"
            "0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
            "Effect, Text",
        ]
        + screen.events
    ) + "\n"


def _render(work: Path) -> None:
    fonts_rel = assets.stage_fonts(work)
    (work / "app.ass").write_text(build_script(), encoding="utf-8")
    RUSH.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.ffmpeg(
        [
            "-f", "lavfi",
            "-i", "color=c=0x%s:s=%dx%d:r=%d:d=%.3f"
                  % (BACKGROUND[1:], WIDTH, HEIGHT, FPS, DURATION),
            "-vf", "subtitles=app.ass:fontsdir=%s" % fonts_rel,
            "-c:v", "libx264", "-preset", "medium", "-crf", "14",
            "-pix_fmt", "yuv420p", "-r", str(FPS),
            str(RUSH.resolve()),
        ],
        cwd=work,
    )


if __name__ == "__main__":
    sys.exit(main())
