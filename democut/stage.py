"""Everything the picture is made of, measured before anything is drawn.

This is the Python half of ``motion/src/props.ts``: it turns a plan, a preset
and a measured voice-over into the exact rectangles, type sizes, camera
keyframes, stickers and beats Remotion draws, and into the geometry QA checks
against the decoded pixels. Keep the two files in sync.

One rule explains most of the code below: a scene is laid out around its
*proof*. The camera frames the plan's focus, stickers take the slots that hide
the least of it, captions have a band of their own underneath the window, and a
scene that carries a privacy mask holds dead still until QA has looked at it.
"""

from __future__ import annotations

import math
import re
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from democut import (assets, attention, camera, clearance, endcard, episode, ffmpeg, overlays, rhythm,
                     style, theme)
from democut import fontmetrics as fonts
from democut import render as render_module
from democut.plan import EditPlan, Rect, Scene, same_word
from democut.terminal_type import fit_terminal_block, wrap_command

SCHEMA = 2

# A scene carrying a privacy mask holds its pose for this long before the
# camera moves. QA reads a mask back at min(0.5 s, half the scene).
MASK_HOLD_FRAMES = 24

# Mirrors of numbers the components draw with.
TYPING_SPEED = 2.2          # TerminalScene.tsx, characters per frame
TRACKING = -0.02            # Display.tsx, ems
ACCENT_SCALE = 1.16         # Instrument Serif is small for its size
BLOCK_CONTRAST = 1.5        # an accent block closer than this to its ground gets lost
WORD_PADDING = 0.13         # Captions.tsx, ems
WORD_GAP = 0.1              # Captions.tsx, ems
TITLE_GAP = 0.2             # Display.tsx, column gap of a rising line, ems
STICKER_EDGE = 11           # Stickers.tsx, the die-cut border
LOGO_ROOM = 460              # the tallest a logo gets on a look's end card
EDGE_LABEL = 26             # Stage.tsx, the film-edge code

# How much of the window a focus region fills once the camera has landed.
FOCUS_FILL = 0.96
MAX_POSE_SCALE = 3.2
# The two moves the camera alternates between on the beat.
WIDE = 0.88
TIGHT = 1.13
CLICK_PUNCH = 1.22
CLICK_FRAMES = 26
MAX_HERO = 3.6              # times the transcript, for a two-letter result
EDGE_MARGIN = 14.0          # window pixels left beside a focus shot close

# How much of a source filling the window may be cropped away before the
# scene falls back to showing it whole, on a shorter or narrower card.
MAX_COVER_WIDTH_LOSS = 0.12
MAX_COVER_HEIGHT_LOSS = 0.32
MIN_REVEAL_SLACK = 40
MIN_WINDOW_HEIGHT_RATIO = 0.24
TARGET_WINDOW_HEIGHT_RATIO = 0.62

PROOF_TYPES = ("capture", "terminal", "artifact", "split")

# The hook: the raw frame for two thirds of a second, then the blade.
COVER_SIZE, COVER_MIN_SIZE = 260, 110
# Rotated and die-cut, a sticker is a little larger than itself.
STICKER_AIR = 10            # around what a look really draws of one
TITLE_AIR = 44              # from a look's opening title down to its card
CARD_INSET = 26             # and from that card's border to what is stuck on it
PULSE_REACH = 10.0          # pixels a beat may push that card up towards it
STICKER_GRID = (13, 37)     # the places tried for one, across and down
# How small a sticker or an emoji gets, for want of room, before it covers something.
STICKER_FLOOR = 60
EMOJI_FLOOR = 110
STICKER_PEEL = 6            # Stickers.tsx, frames a sticker takes to leave
END_STICKER_MIN = 1.3       # seconds a sticker of the end card stays, at least
COVER_LOOK_MIN_SIZE = 60    # a wide face still has to hold its longest word
COVER_MARGIN = 90           # nothing on the cover comes closer to an edge
COVER_NUMBER = {"size": 44, "height": 72, "step": 116}     # the chip of an episode
COVER_TILT = 2.5            # Cover.tsx, degrees the proof leans
COVER_EDGE = {"left": 10, "top": 10, "right": 30, "bottom": 34}  # its ring and shadow

# A private area, PosedMedia.tsx. The chip overhangs the rectangle far enough
# for its round corners to uncover none of it.
MASK_OUTSET, MASK_RADIUS = 6, 16
MASK_LABEL = {"fr": "MASQUÉ", "en": "HIDDEN"}
MASK_LABEL_MIN, MASK_LABEL_MAX = 26, 44
HOOK_SIZE = 132            # the opening headline, when it has the room
HOOK_CARD_HEIGHT = 620     # what a look's poster leaves to the opening picture
HOOK_STICKER = 130         # what is stuck beside its last row needs room too
HOOK_ADVANCE = 34           # a character of it is at least this wide, in any face
HOOK_ROW = 96              # and to each row of an opening transcript
OUTRO_SHARE = 0.52         # when a look's end card turns to its wordmark
OUTRO_MIN = 1.3            # seconds its title has the card for, at least
OUTRO_SIZE = 460
VERSUS_CUT_AT = 0.68
VERSUS_CUT_FRAMES = 9

Box = Dict[str, float]


class StageError(RuntimeError):
    """The plan asks for something that cannot be laid out."""


def _rect(x, y, w, h) -> Dict[str, int]:
    return {"x": int(round(x)), "y": int(round(y)),
            "w": int(round(w)), "h": int(round(h))}


def _centre(box: Box) -> Tuple[float, float]:
    return box["x"] + box["w"] / 2.0, box["y"] + box["h"] / 2.0


def _intersect(one: Box, other: Box) -> Box:
    left, top = max(one["x"], other["x"]), max(one["y"], other["y"])
    return {"x": left, "y": top,
            "w": max(0.0, min(one["x"] + one["w"], other["x"] + other["w"]) - left),
            "h": max(0.0, min(one["y"] + one["h"], other["y"] + other["h"]) - top)}


def runs_of(text: str, accent: str = "") -> List[Tuple[str, str]]:
    """Words, and which one is the accent; French punctuation stays attached."""
    words = re.findall(r"\S+(?:\s+[:;!?\u00bb%]+(?!\S))*", text)
    found = [("accent" if same_word(word, accent) else "display") for word in words]
    if found.count("accent") > 1:       # the plan marked one of them, not all
        first = found.index("accent")
        found = ["display" if role == "accent" and index != first else role
                 for index, role in enumerate(found)]
    return list(zip(words, found))


def _as_props(lines) -> List[List[Dict]]:
    return [[{"text": word, "accent": role == "accent"} for word, role in line]
            for line in lines]


class TypeSetting(object):
    """How a preset sets type: faces, tracking, case and spacing.

    The components read the same numbers from ``theme``; what is measured here
    is what they draw.
    """

    def __init__(self, preset: Dict):
        look = preset.get("look")
        self.look = look
        self.faces, self.scale = faces_of(preset)
        named = look["faces"] if look else {}
        self.label = named.get("label", "display")
        self.plain = named.get("label", "label")
        self.caption = named.get("caption", "display")
        # The spoken word may switch to another face: room is made for the wider.
        self.spoken = named.get("caption_active", self.caption)
        self.tracking = float(look["tracking"]) if look else TRACKING
        self.word_padding = float(look["word_padding"]) if look else WORD_PADDING
        self.word_gap = float(look["word_gap"]) if look else WORD_GAP
        self.mono_advance = (fonts.text_width("0", named["mono_bold"], 1.0) if look else 0.6)
        self.leading = float(look["leading"]) if look else 1.04
        self.title_gap = (min(0.5, fonts.text_width(" ", self.faces["display"], 1.0))
                          if look else TITLE_GAP)

    def cased(self, text: str) -> str:
        return text.upper() if self.look and self.look["upper"] else text

    def spoken_case(self, text: str) -> str:
        return text.upper() if self.look and self.look["caption_upper"] else text

    def width(self, text: str, size: float, tracking: Optional[float] = None) -> float:
        """A sticker or a label."""
        return fonts.text_width(text, self.label, size,
                                self.tracking if tracking is None else tracking)

    def caption_width(self, words: Sequence[str], size: float) -> float:
        """Width of a caption pop as it is drawn: cased, highlight padding included."""
        words = [self.spoken_case(word) for word in words]
        return (sum(max(fonts.text_width(word, face, size, self.tracking)
                        for face in {self.caption, self.spoken})
                    + 2 * round(size * self.word_padding) for word in words)
                + round(size * self.word_gap) * max(0, len(words) - 1))


def sticker_lines(text: str, one_line: int = 11) -> List[str]:
    """One line for a stamp; two balanced ones once it is a phrase."""
    words = text.split()
    if len(text) <= one_line or len(words) < 2:
        return [text]
    splits = [(" ".join(words[:at]), " ".join(words[at:])) for at in range(1, len(words))]
    return list(min(splits, key=lambda pair: max(map(len, pair))))


class Staging(object):
    """The public directory Remotion serves: fonts, media, narration."""

    def __init__(self, root: Path):
        self.root = Path(root)
        (self.root / "media").mkdir(parents=True, exist_ok=True)
        self._media = {}  # type: Dict[str, str]
        self._count = 0
        self.add_fonts(assets.FONT_ROLES)

    def add_fonts(self, roles: Iterable[str]) -> None:
        folder = self.root / "fonts"
        folder.mkdir(parents=True, exist_ok=True)
        for name in sorted({assets.font_file(role) for role in roles}):
            source = assets.FONTS_DIR / name
            if source.is_file():
                shutil.copyfile(str(source), str(folder / name))

    def add(self, source) -> str:
        """Copy a source file in under an ASCII name and return its URL path.

        Remotion fetches everything over HTTP from the public directory, so a
        rush living at ``C:\\Users\\Élodie\\Démo vidéo.mp4`` is copied rather
        than linked: the original is never touched, and the name the browser
        sees has no encoding question in it.
        """
        key = str(Path(source).resolve())
        if key in self._media:
            return self._media[key]
        self._count += 1
        suffix = Path(source).suffix.lower() or ".bin"
        name = "media/src-%02d%s" % (self._count, suffix)
        shutil.copyfile(key, str(self.root / name))
        self._media[key] = name
        return name

    def adopt(self, path, name: str) -> str:
        """Bring in a file DemoCut generated (a still, the soundtrack)."""
        shutil.copyfile(str(path), str(self.root / "media" / name))
        return "media/" + name


class MotionBuild(object):
    def __init__(self, props: Dict, geometry: List[Dict], legibility: Dict,
                 rhythm_report: Dict, overlay_report: List[Dict],
                 layout: Dict, warnings: List[str]):
        self.props = props
        self.geometry = geometry
        self.legibility = legibility
        self.rhythm = rhythm_report
        self.overlays = overlay_report
        self.layout = layout
        self.warnings = warnings


def faces_of(preset: Dict) -> Tuple[Dict[str, str], Dict[str, float]]:
    """The font role a title and its accent word are set in, and their scale."""
    chosen = preset.get("type") or style.TYPES["maison"]
    faces = {"display": chosen["title"], "accent": chosen["accent"]}
    return faces, {run: ACCENT_SCALE if face == "accent" else 1.0
                   for run, face in faces.items()}


def tones_of(colours: Dict) -> Dict[str, Dict]:
    """The four grounds, and what stands out on each of them.

    ``mark`` is a line or a frame, ``word`` a coloured word and ``highlight`` a
    printed block behind one; ``cut`` is the line through the logo's C, in the
    other colour of the pair, moved until it shows on this very ground. As a line or a word the accent has a version for
    dark grounds and one for light grounds, because no single colour reads on
    both. A ground or a block carries its own ink, so it keeps the accent vivid:
    darkened to read as type on paper, a yellow turns to olive.
    """
    accent, alert = colours["accent"], colours["alert"]
    fill = style.accent_roles(colours)["accent_fill"]
    on_ink = colours.get("accent_on_ink", accent)
    on_paper = colours.get("accent_on_paper", accent)

    def printed(ground: str) -> Dict[str, str]:
        return {"ground": ground, "ink": theme.ink_on(ground)}
    ink, paper = printed(theme.PALETTE["ink"]), printed(theme.PALETTE["paper"])
    volt, tomato = printed(fill), printed(alert)

    def slab(tone: Dict[str, str]) -> Dict[str, str]:
        """The neutral block that stands out on a colour."""
        return ink if tone["ink"] == ink["ground"] else paper
    return {
        "ink": dict(ink, mark=on_ink, highlight=printed(fill), cut=on_ink,
                    word=style.adjust_accent(on_ink, "ink")),
        "paper": dict(paper, mark=paper["ink"], highlight=printed(fill),
                      cut=style.cut_line(alert, paper["ground"]),
                      word=style.adjust_accent(on_paper, "paper")),
        "volt": dict(volt, mark=volt["ink"], word=volt["ink"],
                     highlight=slab(volt), cut=style.cut_line(alert, fill)),
        "tomato": dict(tomato, mark=tomato["ink"], word=tomato["ink"],
                       cut=style.cut_line(fill, alert),
                       highlight=printed(fill) if theme.contrast(fill, alert) >= BLOCK_CONTRAST
                       else slab(tomato)),
    }


def theme_of(preset: Dict) -> Dict:
    """The preset's look, in the shape the React components read."""
    colours, motion = preset["colours"], preset["motion"]
    roles = style.accent_roles(colours)
    look = preset.get("look")
    # The result line is a printed block here, and type in the FFmpeg engine.
    result = colours.get("accent_fill", colours["terminal_result"])
    faces, scale = faces_of(preset)
    themed = {
        "name": preset["name"],
        "accentFill": roles["accent_fill"],
        "accentText": roles["accent_text"],
        "alert": colours["alert"],
        "background": colours["background"],
        "surface": colours["surface"],
        "border": colours["border"],
        "text": colours["text"],
        "muted": colours["muted"],
        "grain": float(motion["grain"]),
        "energy": float(motion["energy"]),
        "terminalBackground": colours["terminal_background"],
        "terminalText": colours["terminal_text"],
        "terminalCommand": colours["terminal_command"],
        "terminalResult": {"ground": result, "ink": theme.ink_on(result)},
        "mask": colours["mask"],
        "maskHatch": theme.PALETTE["grey_400"],
        "tones": tones_of(colours),
        "fonts": {role: dict(theme.TYPE[role], file=assets.FONT_ROLES[role])
                  for role in assets.MOTION_ROLES},
        "type": {"title": {"role": faces["display"], "scale": scale["display"]},
                 "accent": {"role": faces["accent"], "scale": scale["accent"]}},
    }  # type: Dict[str, Any]
    if look:
        setting = TypeSetting(preset)
        named = dict(look["faces"], display=look["faces"]["title"])
        del named["title"]
        themed["fonts"] = {name: look_face(role) for name, role in named.items()}
        themed["type"] = {"title": {"role": "display", "scale": 1.0},
                          "accent": {"role": "accent", "scale": 1.0}}
        themed["tones"] = look["tones"]
        themed["maskHatch"] = colours["mask_hatch"]
        themed["terminalPrompt"] = colours["terminal_prompt"]
        themed["terminalResult"] = {"ground": colours["terminal_result"],
                                    "ink": colours["terminal_result_ink"]}
        themed["look"] = {
            "slug": look["slug"], "palette": look["palette"], "knobs": look["knobs"],
            "tracking": setting.tracking, "wordPadding": setting.word_padding,
            "wordGap": setting.word_gap, "titleGap": round(setting.title_gap, 4),
            "monoAdvance": round(setting.mono_advance, 4)}
    return themed


def look_face(role: str) -> Dict[str, Any]:
    """One of a look's fonts, as the components load it."""
    if role in assets.LOOK_FONTS:
        face = assets.LOOK_FONTS[role]
        return {"family": "DemoCut " + role, "weight": int(face["weight"]),
                "style": face["style"], "file": face["file"]}
    return dict(theme.TYPE[role], file=assets.FONT_ROLES[role])


class _Layout(object):
    """A source placed in its window, with the camera that films it."""

    def __init__(self, window: Dict[str, int], crop: Dict[str, int], layout: Dict,
                 cover: bool, base: float, focus: Optional[Box], band):
        self.window = window
        self.crop = crop
        self.layout = layout
        self.cover = cover
        self.base = base              # pose scale that frames the focus
        self.focus = focus            # media-layer pixels
        self.band = band              # window-local rows the focus sits in
        self.poses = []  # type: List[Dict]
        # What the camera follows by itself, as (frame, focus, base).
        self.stops = []  # type: List[Tuple[int, Box, float]]

    def look_at(self, frame: int) -> None:
        """Make the stop in force at ``frame`` the focus."""
        for at, focus, base in self.stops:
            if at <= frame or at == self.stops[0][0]:
                self.focus, self.base = focus, base

    def focus_at(self, frame: int) -> Optional[Box]:
        found = self.focus
        for at, focus, _ in self.stops:
            if at <= frame or at == self.stops[0][0]:
                found = focus
        return found

    @property
    def size(self) -> Tuple[int, int]:
        return self.window["w"], self.window["h"]


class Builder(object):
    def __init__(self, plan: EditPlan, preset: Dict, staging: Staging,
                 work: Path, library=None):
        self.plan = plan
        self.preset = preset
        self.motion = preset["motion"]
        self.type = TypeSetting(preset)
        self.look = self.type.look
        self.faces, self.scale = self.type.faces, self.type.scale
        self.staging = staging
        self.work = Path(work)
        self.library = library
        self.fps = int(preset["output"]["fps"])
        self.width = int(preset["output"]["width"])
        self.height = int(preset["output"]["height"])
        self.text_metrics = []  # type: List[Dict]
        self.geometry = []  # type: List[Dict]
        self.events = []  # type: List[Dict]
        self.overlay_report = []  # type: List[Dict]
        self.reach = clearance.reach_of(self.look)
        self.knobs = self.look["knobs"] if self.look else {}
        self.layout = {"min_gap": clearance.MIN_GAP, "row_gap": clearance.ROW_GAP,
                       "scenes": []}  # type: Dict[str, Any]
        self.warnings = []  # type: List[str]
        self._terminal_size = None  # type: Optional[int]
        self._hook_size = None      # type: Optional[int]
        self._turn = 0                # cycles the angles stickers are put at

    # -- small helpers ---------------------------------------------------
    def frames(self, seconds: float) -> int:
        return frame_at(float(seconds), self.fps)

    def record(self, scene_id: str, role: str, size: float, text: str = "") -> None:
        self.text_metrics.append({"scene": scene_id, "role": role,
                                  "size_px": int(size), "characters": len(text)})

    def event(self, scene: Scene, frame: float, kind: str) -> None:
        at = (self.frames(scene.start_time) + frame) / float(self.fps)
        self.events.append({"at": round(at, 4), "kind": kind, "scene": scene.id})

    def column(self) -> Dict[str, int]:
        window = self.motion["window"]
        return {"x": int(window["x"]), "w": int(window["w"])}

    def window(self) -> Dict[str, int]:
        window = self.motion["window"]
        return _rect(window["x"], window["y"], window["w"], window["h"])

    def window_box(self, rect: Dict[str, int]) -> Dict:
        return dict(rect, radius=int(self.motion["window"]["radius"]))

    def caption_band(self) -> Dict[str, int]:
        caption = self.motion["caption"]
        return {"top": int(caption["top"]),
                "bottom": int(caption["top"]) + int(caption["line_height"])}

    def hud_strip(self) -> Box:
        """The band the timecode and disclosure chips are drawn in."""
        hud, column = self.motion["hud"], self.column()
        return _rect(column["x"], int(hud["y"]), column["w"], int(hud["height"]))

    def hud_bottom(self) -> int:
        """First free row under the timecode, in frame pixels."""
        hud = self.motion["hud"]
        return int(hud["y"]) + int(hud["height"]) + 16

    def grounds(self) -> List[str]:
        """The ground of every scene, no two in a row alike."""
        named = {"accent": "volt"}
        cycle = self.motion["stage_tones"]
        chosen = {"title": self.motion["title_tone"], "cta": self.motion["cta_tone"]}
        tones = [chosen.get(scene.type, cycle[index % len(cycle)])
                 for index, scene in enumerate(self.plan.scenes)]
        tones = [named.get(tone, tone) for tone in tones]
        if len(cycle) == 1:
            return tones  # A preset with one ground means it.
        # The end card keeps its own ground: the scene before it gives way.
        for index in range(1, len(tones)):
            last = index == len(tones) - 1
            moved = index - 1 if last else index
            if tones[index] == tones[index - 1]:
                around = tones[max(0, moved - 1):moved + 2]
                tones[moved] = next(tone for tone in list(cycle) + ["ink", "paper", "volt"]
                                    if tone not in around)
        return tones

    # -- one scene -------------------------------------------------------
    def build_scene(self, scene: Scene, index: int, entering: int, leaving: int) -> Dict:
        """``entering`` and ``leaving`` are the frames shared with neighbours."""
        duration = max(2, self.frames(scene.start_time + scene.duration)
                       - self.frames(scene.start_time))
        masks = list(scene.masks) + [m for panel in scene.panels for m in panel.masks]
        common = {
            "id": scene.id,
            "from": self.frames(scene.start_time),
            "durationInFrames": duration,
            "opening": index == 0,
            "steady": bool(masks),
            "tone": self.grounds()[index],
            "headline": None,
            "overlays": [],
            "pulses": [],
            "shakes": [],
            "timecode": self.frames(scene.start_time),
            "rec": False,
        }
        if index == 0:
            self.event(scene, 0, "open")
        # The first and last frame at which this scene has the screen alone.
        span = (entering, duration - leaving)
        versus = (scene.type == "split"
                  and [panel.fit for panel in scene.panels] == ["contain", "fill"])
        build = {"capture": self.capture_scene, "artifact": self.capture_scene,
                 "terminal": self.terminal_scene, "title": self.title_scene,
                 "cta": self.title_scene,
                 "split": self.versus_scene if versus else self.split_scene}[scene.type]
        built = build(scene, common, span)
        if built.get("card"):
            most = PULSE_REACH / (built["card"]["h"] * max(0.1, float(self.motion["energy"])))
            for pulse in built["pulses"]:
                pulse["strength"] = min(pulse["strength"], round(most, 4))
        self.layout["scenes"].append({"scene": scene.id, "shapes": self.shapes(scene, built)})
        return built

    # -- what is really covered ------------------------------------------
    def title_shapes(self, block: Dict) -> List[List[List[float]]]:
        """One shape per line of a title, as wide and as tilted as it is drawn."""
        rect, size, pitch = block["rect"], block["size"], block["lineHeight"]
        pad_x, pad_y = block.get("paddingX", 0), block.get("paddingY", 0)
        found = []
        if pad_y or not self.look:      # a plate per line, straight
            step = pitch + 2 * pad_y + (10 if pad_y else 0)
            for index, runs in enumerate(self._runs_of(block)):
                wide = fonts.runs_width(runs, size, self.type.tracking, self.scale, self.faces)
                found.append(clearance.quad(_rect(rect["x"], rect["y"] + index * step,
                                                  wide + 2 * pad_x, pitch + 2 * pad_y)))
            return found
        drawn = self.reach["title"]
        for index, runs in enumerate(self._runs_of(block)):
            wide = (sum(fonts.text_width(word, self.faces[role], size, self.type.tracking)
                        for word, role in runs) + size * self.type.title_gap * (len(runs) - 1))
            above = below = 0.0         # from the middle of the line
            for word, role in runs:
                face = fonts.metrics(self.faces[role])
                base = (face.ascent - face.descent) / 2.0
                up, down = (face.ink(word) if drawn["hold"] == "ink"
                            else (face.ascent, face.descent))
                above, below = max(above, (up - base) * size), max(below, (down + base) * size)
            if drawn["hold"] == "line":
                above, below = pitch / 2.0, pitch / 2.0
            line = {"x": float(rect["x"]), "y": rect["y"] + (index + 0.5) * pitch - above,
                    "w": wide, "h": above + below}
            turn = clearance.turned(self.reach, self.knobs, drawn["turn"][index % len(drawn["turn"])])
            found.append(clearance.quad(
                line, [side * size for side in drawn["edge"]], turn,
                (line["x"] + wide * drawn.get("pivot", 0.5), rect["y"] + (index + 0.5) * pitch)))
        return found

    def card_top(self, block: Dict, poster: bool = True) -> int:
        """Where the card may start under an opening title: under its lowest
        letter or tilted plate, with room for what the look draws above a card."""
        low = max(point[1] for shape in self.title_shapes(block) for point in shape)
        above = clearance.rise(self.window()["w"], self.reach, self.knobs, poster)
        return int(math.ceil(max(block["rect"]["y"] + block["rect"]["h"] + 40,
                                 low + TITLE_AIR + above)))

    def title_air(self, block: Dict) -> List[Tuple[Box, float]]:
        """What nothing may be stuck on: each line of a title and the air around it."""
        air = clearance.MIN_GAP - STICKER_AIR + 2
        found = [clearance.bounds(shape) for shape in self.title_shapes(block)]
        return [(_rect(box["x"] - air, box["y"] - air, box["w"] + 2 * air, box["h"] + 2 * air),
                 20.0) for box in found]

    def card_edge(self, common: Dict) -> List[Tuple[Box, float]]:
        """A sticker is on the card, or failing that above it, never across its edge."""
        card = common.get("card")
        if not card:
            return []
        top = min(point[1] for shape in clearance.card(card, self.reach, self.knobs, True)
                  for point in shape)
        lean = 2 * (card["y"] - top)
        window = self.window()
        return [(_rect(window["x"], top - 4, window["w"], lean / 2 + 24), 20.0),
                (_rect(window["x"], window["y"], window["w"], top - window["y"]), 2.0)]

    def outer(self, face: Dict, size: Tuple[float, float]) -> Tuple[float, float]:
        """The room a sticker takes once it is stuck at its angle."""
        box = clearance.bounds(self.sticker_shape(_rect(0, 0, *size), face.get("rotate", 0.0)))
        return box["w"] + 2 * STICKER_AIR, box["h"] + 2 * STICKER_AIR

    @staticmethod
    def _runs_of(block: Dict) -> List[List[Tuple[str, str]]]:
        return [[(run["text"], "accent" if run["accent"] else "display") for run in line]
                for line in block["lines"]]

    def sticker_shape(self, box: Dict, rotate: float) -> List[List[float]]:
        drawn = self.reach["sticker"]
        turn = clearance.turned(self.reach, self.knobs, rotate) if drawn["turn"] else 0.0
        return clearance.quad(box, [drawn["edge"]] * 4, turn)

    def shapes(self, scene: Scene, built: Dict) -> List[Dict]:
        """Everything that must keep its distance, for ``clearance`` to measure."""
        found = []  # type: List[Dict]
        end = built["durationInFrames"]
        versus = built["type"] == "versus"
        # A look's opening goes away whole with the cut to the finished frame.
        until = built["cutAt"] if versus and self.look else end

        def add(what: str, corners, start: int, stop: int, text: str = "", **more) -> None:
            found.append(dict({"what": what, "from": start, "until": stop,
                               "corners": corners}, **dict({"text": text} if text else {}, **more)))
        block = built.get("headline") or built.get("title")
        if block:
            stop = built["outro"]["at"] if built.get("outro") else min(until, block.get("until", end))
            for runs, corners in zip(self._runs_of(block), self.title_shapes(block)):
                add("title", corners, block.get("at", 0), stop, " ".join(word for word, _ in runs))
        card = built["before"]["box"] if versus else built.get("card")
        if card and built["opening"]:
            for corners in clearance.card(card, self.reach, self.knobs, not versus):
                add("card", corners, 0, until)
        if built["type"] == "terminal":
            window = built["window"]
            for row in built["rows"]:
                rect = _rect(window["x"] + built["paddingX"],
                             window["y"] + built["paddingY"] + row["top"],
                             len(row["text"]) * self.type.mono_advance * row["size"],
                             row["height"])
                if row["text"].strip() and row["top"] + row["height"] <= built["innerHeight"]:
                    add("row", clearance.quad(rect), row["at"], end, row["text"])
        named = [item.text() for item in scene.overlays if item.slot]
        for item in built["overlays"]:
            if item["kind"] == "image" and item["mode"] == "insert":
                continue
            text = " ".join(item.get("lines", []))
            add("sticker", self.sticker_shape(item["box"], item["rotate"]), item["at"],
                min(end, item["until"]), text or item["kind"],
                **({"placed": True} if text in [self.type.cased(name) for name in named] else {}))
        return found

    # -- headline --------------------------------------------------------
    def runs(self, text: str, accent: str) -> List[Tuple[str, str]]:
        """Which word is the accent, then the look's case."""
        return [(self.type.cased(word), role) for word, role in runs_of(text, accent)]

    def hook_size(self, scene: Scene) -> int:
        """How big the opening headline may start: a look's opening is a poster,
        as long as what it introduces keeps its room underneath."""
        if not self.look:
            return HOOK_SIZE
        if self._hook_size is None:
            size, floor = int(self.motion["title"]["size"]), int(self.motion["title"]["min_size"])
            needed = HOOK_CARD_HEIGHT
            if scene.type == "terminal":
                rows = self.fit_rows(scene, self.motion["terminal"]["max_font_size"])
                needed = rows * HOOK_ROW + 2 * int(self.motion["terminal"]["padding_y"])
                if any(item.kind == "sticker" for item in scene.overlays):
                    needed += HOOK_STICKER
            window = self.window()
            bottom = window["y"] + window["h"] - needed
            while size > floor:
                probe, count = {}, len(self.text_metrics)   # type: Dict, int
                rect = self.headline(scene, probe, "ink", self.hud_bottom() + 8, 0, size=size,
                                     max_lines=5)
                del self.text_metrics[count:]
                if rect is None or self.card_top(probe["headline"]) <= bottom:
                    break
                size -= 4
            self._hook_size = size
        return self._hook_size

    def fit_rows(self, scene: Scene, size: float) -> int:
        """Rows a transcript takes once wrapped at a comfortable size."""
        window, config = self.window(), self.motion["terminal"]
        advance = float(config["mono_advance"])
        columns = int((window["w"] - 2 * int(config["padding_x"]))
                      / (min(HOOK_ROW / 1.5, float(size)) * advance))
        return sum(len(wrap_command(render_module.terminal_text(line), columns))
                   for line in scene.lines)

    def headline(self, scene: Scene, common: Dict, tone: str, top: int, until: int,
                 at: int = 0, size: Optional[int] = None,
                 max_lines: Optional[int] = None) -> Optional[Dict]:
        if not scene.headline.strip():
            return None
        config = self.motion["headline"]
        pad_x, pad_y = int(config["padding_x"]), int(config["padding_y"])
        if self.look:
            # The opening one is the poster; a later one is printed on a plate.
            pad_x, pad_y = (0, 0) if scene is self.plan.scenes[0] else (22, 6)
            tone = common.get("tone", tone)
        usable = self.column()["w"] - 2 * 26 - 2 * pad_x
        lines, chosen = fonts.fit_runs(
            self.runs(scene.headline, scene.accent.get("headline", "")), usable,
            size or int(config["size"]), int(config["min_size"]),
            max_lines or int(config["max_lines"]), self.type.tracking, self.scale, self.faces)
        line_height = int(round(chosen * self.type.leading))
        widest = max(fonts.runs_width(line, chosen, self.type.tracking, self.scale, self.faces)
                     for line in lines)
        strip = line_height + 2 * pad_y + (0 if self.look and not pad_y else 10)
        rect = _rect(self.column()["x"] + 26, top, widest + 2 * pad_x, strip * len(lines))
        self.record(scene.id, "headline", chosen, scene.headline)
        common["headline"] = {
            "lines": _as_props(lines), "size": chosen, "lineHeight": line_height,
            "paddingX": pad_x, "paddingY": pad_y, "rect": rect,
            "at": at, "until": until, "tone": tone,
        }
        return rect

    # -- the camera ------------------------------------------------------
    def frame_source(self, scene_id: str, size: Tuple[int, int],
                     crop: Dict[str, int], focus: Optional[Rect], fit: str,
                     top: int = 0, bottom: int = 0,
                     stops: Sequence[attention.Stop] = ()) -> _Layout:
        """Size the window to a source and find the pose that frames its focus.

        ``top`` and ``bottom`` are rows of the window something else is using.
        ``stops`` are the parts of it to follow when the plan names none.
        """
        if stops:
            widest = max(stops, key=lambda stop: stop.w)
            focus = Rect(widest.x, widest.y, widest.w, widest.h)
        base = self.window()
        cover_scale = max(base["w"] / float(crop["w"]), base["h"] / float(crop["h"]))
        clear = base["h"] - top - bottom
        if focus:
            target = min(base["w"] * FOCUS_FILL / focus.w, clear * FOCUS_FILL / focus.h)
            scale = cover_scale if stops else min(target, cover_scale)
            zoom = max(1.0, min(MAX_POSE_SCALE, target / scale))
        else:
            lost_w, lost_h = camera.cover_losses(base["w"], base["h"], crop)
            whole = (fit != "fill"
                     and (lost_w > MAX_COVER_WIDTH_LOSS or lost_h > MAX_COVER_HEIGHT_LOSS))
            scale = (min(base["w"] / float(crop["w"]), base["h"] / float(crop["h"]))
                     if whole else cover_scale)
            zoom = 1.0
        width = min(base["w"], int(round(crop["w"] * scale)))
        height = min(base["h"], int(round(crop["h"] * scale)))
        height = max(int(self.height * MIN_WINDOW_HEIGHT_RATIO), height)
        window = _rect(base["x"] + (base["w"] - width) / 2.0,
                       base["y"] + (base["h"] - height) / 2.0, width, height)
        ratio = height / float(self.height)
        if ratio < TARGET_WINDOW_HEIGHT_RATIO - 0.005:
            self.warnings.append(
                "scene %s: its window fills %.0f%% of the frame height, under the "
                "%.0f%% a proof should reach -- give it a narrower `focus`, or a "
                "taller source" % (scene_id, 100 * ratio,
                                   100 * TARGET_WINDOW_HEIGHT_RATIO))
        layout = camera.media_layout(width, height, crop, "cover", scale)

        def in_media(part) -> Box:
            return {"x": layout["offset_x"] + (part.x - crop["x"]) * scale,
                    "y": layout["offset_y"] + (part.y - crop["y"]) * scale,
                    "w": part.w * scale, "h": part.h * scale}
        cover = layout["width"] >= width - 1 and layout["height"] >= height - 1
        placed = _Layout(window, crop, layout, cover, zoom, in_media(focus) if focus else None,
                         # What the camera chose is all worth seeing: none of it under a title.
                         (min(top, height * (0.65 if stops else 0.4)), height - bottom))
        placed.stops = [
            (self.frames(stop.at), in_media(stop),
             max(1.0, min(MAX_POSE_SCALE, base["w"] * FOCUS_FILL / stop.w / scale,
                          clear * FOCUS_FILL / stop.h / scale))) for stop in stops]
        placed.look_at(0)
        return placed

    def follow(self, scene: Scene, crop: Dict[str, int], top: int, bottom: int,
               still: bool) -> List[attention.Stop]:
        """What to follow in a source of another shape than a phone, unless the plan says."""
        window = self.window()
        lost_w, lost_h = camera.cover_losses(window["w"], window["h"], crop)
        if scene.focus or scene.zoom or scene.fit == "whole" or (
                lost_w <= MAX_COVER_WIDTH_LOSS and lost_h <= MAX_COVER_HEIGHT_LOSS):
            return []
        stops = attention.follow(
            scene.source, 0.0 if still else scene.start,
            scene.duration if still else min(scene.duration, scene.end - scene.start), crop,
            window["w"] / float(window["h"] - top - bottom),
            1.0 - lost_w,
            [(mask.x, mask.y, mask.w, mask.h) for mask in scene.masks],
            [(click.at, click.x, click.y) for click in scene.clicks])
        # Closer than its own edge: a view fills the window, the focus fills most of it.
        return [stop._replace(x=stop.x + int(stop.w * (1 - FOCUS_FILL) / 2),
                              y=stop.y + int(stop.h * (1 - FOCUS_FILL) / 2),
                              w=int(stop.w * FOCUS_FILL), h=int(stop.h * FOCUS_FILL))
                for stop in stops]

    def pose(self, placed: _Layout, scale: float, target: Optional[Box] = None,
             inset: float = 0.0) -> Dict[str, float]:
        width, height = placed.size
        return camera.pose_for(width, height, placed.layout, target or placed.focus,
                               placed.band, scale, placed.cover, inset)

    def shoot(self, placed: _Layout, shots: Sequence[camera.Shot], duration: int,
              hold: int, inset: float) -> List[Dict]:
        width, height = placed.size
        layout = placed.layout

        def project(scale: float, x: float, y: float) -> Dict[str, float]:
            return {"scale": scale,
                    "x": camera._clamp_translate(x, width, layout["offset_x"],
                                                 layout["width"], scale, placed.cover),
                    "y": camera._clamp_translate(y, height, layout["offset_y"],
                                                 layout["height"], scale, placed.cover,
                                                 inset)}
        placed.poses = camera.film(shots, duration, hold, self.fps, project)
        return placed.poses

    def shots_for(self, placed: _Layout, beats: Sequence[int], clicks: Sequence[Dict],
                  duration: int, hold: int, inset: float,
                  first: int = 0) -> Tuple[List[camera.Shot], List[Tuple[int, str]]]:
        """Where the camera goes and when, and the events that makes."""
        def shot(at: int, scale: float, target: Optional[Box] = None) -> camera.Shot:
            pose = self.pose(placed, scale, target, inset)
            return camera.Shot(at, pose["scale"], pose["x"], pose["y"])

        def flush(scale: float, right: bool = False) -> float:
            """The pan that keeps one side of the focus on that side's edge.

            Closer than the whole focus, something has to go. A line that runs
            out of the window reads on; one whose first letters are gone does not.
            """
            side = placed.focus["x"] + (placed.focus["w"] if right else 0.0)
            centre = placed.size[0] / 2.0
            margin = EDGE_MARGIN if not right else placed.size[0] - EDGE_MARGIN
            return margin - centre - (side - centre) * scale

        width, height = placed.size
        slack = placed.layout["height"] - height
        events = []  # type: List[Tuple[int, str]]
        if placed.focus is None and placed.cover and slack > MIN_REVEAL_SLACK:
            # A page taller than its window is read from top to bottom, one
            # sprung step per beat.
            stops = [first + 8] + [beat for beat in beats if beat > first + 14]
            shots = [camera.Shot(0, 1.0, 0.0, slack / 2.0 + inset, 0.0)]
            for index, at in enumerate(stops):
                share = (index + 1.0) / len(stops)
                shots.append(camera.Shot(at, 1.0, 0.0, slack * (0.5 - share), 0.0))
                events.append((at, "scroll"))
            return shots, events
        if placed.focus is None:
            # Nothing to look at in particular: the whole card stays in view.
            return [camera.Shot(0, 1.0, 0.0, 0.0, 0.0)], []

        placed.look_at(0)
        base = placed.base
        shots = [shot(0, base if hold else max(1.0, base * 0.8))]
        if not hold:
            shots.append(shot(first + 5, base))
            if base * 0.8 > 1.0:
                events.append((first + 5, "punch"))
        pans = [at for at, _, _ in placed.stops[1:] if at < duration]
        for at in pans:
            placed.look_at(at)
            pan = shot(at, placed.base)
            pan.pace = camera.PAN
            shots.append(pan)
            events.append((at, "scroll"))
        settled = self.frames(camera.PAN_SECONDS)
        # Never leave on a detail: the scene ends on the whole focus.
        last = duration - int(0.7 * self.fps)
        away = False
        turn = 0
        for beat in beats:
            if beat < max(hold, first + 10):
                continue
            if any(click["at"] - 4 <= beat <= click["at"] + CLICK_FRAMES + 4
                   for click in clicks):
                continue
            if any(at - 8 <= beat <= at + settled for at in pans):
                away = False            # the pan is what happens
                continue
            placed.look_at(beat)
            focus, base = placed.focus, placed.base
            wide = max(1.0, base * WIDE)
            halves = [dict(focus, h=focus["h"] * 0.6),
                      dict(focus, y=focus["y"] + focus["h"] * 0.4, h=focus["h"] * 0.6)]
            if away or beat > last:
                shots.append(shot(beat, base))
                away = False
            elif base / wide > 1.06 and turn % 2 == 1:
                shots.append(shot(beat, wide))
                away = True
            else:
                near = shot(beat, base * TIGHT, halves[(turn // 2) % 2])
                near.x = flush(near.scale)
                shots.append(near)
                away = True
            turn += 1
            events.append((beat, "punch"))
        for click in clicks:
            at = max(hold, click["at"] - 2)
            placed.look_at(at)
            focus, base = placed.focus, placed.base
            spot = {"x": click["x"] - 1, "y": click["y"] - 1, "w": 2, "h": 2}
            near = self.pose(placed, base * CLICK_PUNCH, spot, inset)
            home = self.pose(placed, base, None, inset)
            # Two thirds of the way down to it, and flush with the side of the
            # focus it happened on: the click is close without getting lost.
            across = (spot["x"] - focus["x"]) / max(1.0, focus["w"])
            shots.append(camera.Shot(at, near["scale"], flush(near["scale"], across > 0.72),
                                     home["y"] + (near["y"] - home["y"]) * 0.66))
            following = [other["at"] for other in clicks if other["at"] > click["at"]]
            if not following or min(following) > at + CLICK_FRAMES + 8:
                shots.append(shot(at + CLICK_FRAMES, base))
                events.append((at + CLICK_FRAMES, "punch"))
        placed.look_at(duration)
        if away:
            shots.append(shot(max(last, max(shot.at for shot in shots) + 12), placed.base))
        return shots, events

    # -- overlays --------------------------------------------------------
    def schedule(self, scene: Scene, span: Tuple[int, int], duration: int,
                 earliest: int, extra: Sequence[Dict] = ()) -> List[Dict]:
        """Give every overlay its frames: the plan's, or an even spread."""
        last_scene = scene is self.plan.scenes[-1]
        latest = duration if last_scene else span[1]
        wanted = [item for item in scene.overlays if item.mode != "background"]
        asked = self.motion.get("stickers", "beaucoup")
        limit = asked if isinstance(asked, int) else style.STICKERS[asked]
        if limit is not None:
            stuck = [item for item in wanted if item.kind in ("sticker", "emoji")]
            wanted = [item for item in wanted if item not in stuck[limit:]]
        free = [item for item in wanted if item.at is None]
        room = max(1.0, latest - earliest - 18.0)
        timed = list(extra)
        for item in wanted:
            insert = item.kind == "web_image" and item.mode == "insert"
            hold = item.hold or (overlays.INSERT_HOLD if insert
                                 else overlays.DEFAULT_HOLD[item.kind])
            at = (self.frames(item.at) if item.at is not None
                  else earliest + int(room * free.index(item) / len(free)))
            if at < earliest and earliest >= MASK_HOLD_FRAMES:
                at = earliest           # never while QA is reading a mask
            until = min(latest, at + self.frames(hold))
            if until - at < 10:
                self.warnings.append(
                    "scene %s: no time left for its %s at %.1f s, dropped"
                    % (scene.id, item.kind, at / float(self.fps)))
                continue
            timed.append({"overlay": item, "at": at, "until": until})
        return sorted(timed, key=lambda entry: entry["at"])

    def angle(self, shape: str) -> float:
        self._turn += 1
        if shape == "tape":
            return (-3.0, 2.5)[self._turn % 2]
        return (-6.0, 5.0, -4.0, 7.0)[self._turn % 4]

    def sticker(self, scene_id: str, text: str, tone: str, shape: str,
                size: Optional[int] = None, max_width: float = 620.0) -> Dict:
        text = self.type.cased(text)
        lines = [text] if shape == "tape" else sticker_lines(
            text, 7 if shape == "burst" else 11)
        chosen = size or {"stamp": 108, "tape": 60, "burst": 84}[shape]

        def widest(at_size: float) -> float:
            return max(self.type.width(line, at_size) for line in lines)
        while chosen > 48 and widest(chosen) + 0.68 * chosen > max_width:
            chosen -= 2
        width = widest(chosen)
        height = len(lines) * round(chosen * 0.98)
        if shape == "burst":
            side = math.hypot(width, height) / 0.85 * 1.05
            box = (side, side)
        elif shape == "tape":
            box = (width + 28 + 0.7 * chosen, height + 0.34 * chosen)
        else:
            box = (width + 0.68 * chosen, height + 0.44 * chosen)
        self.record(scene_id, "sticker", chosen, text)
        return {"kind": "sticker", "lines": lines, "size": int(chosen), "tone": tone,
                "shape": shape, "rotate": self.angle(shape), "box": box}

    def draw(self, scene: Scene, item, tone: str) -> Optional[Dict]:
        """An overlay's face and its measured size, or None when it is missing."""
        data = item.data
        record = None
        if item.kind in ("emoji", "logo", "web_image"):
            from democut import web_assets
            record = (self.library.cached(web_assets.request_of(item))
                      if self.library else None)
            if record is None:
                return None
            src = self.staging.add(self.library.path(record))
        if item.kind == "sticker":
            return self.sticker(scene.id, data["text"], data["tone"], data["shape"])
        if item.kind == "emoji":
            side = 190 if scene.type == "cta" else 250
            return {"kind": "emoji", "src": src, "rotate": self.angle("emoji"),
                    "box": (side, side)}
        if item.kind == "logo":
            label, size = data["label"], 60
            width = 144 + 56
            if label:
                self.record(scene.id, "sticker", size, label)
                width += 22 + fonts.text_width(label, self.type.plain, size)
            return {"kind": "logo", "src": src, "label": label, "size": size,
                    "rotate": self.angle("stamp"), "box": (width, 200)}
        if item.kind == "counter":
            text = data["prefix"] + overlays.format_number(data["value"]) + data["suffix"]
            size, small = 300, 64
            tight = self.type.tracking if self.look else -0.04
            figure = self.faces["display"] if self.look else "display"
            label = self.type.cased(data["label"])
            while size > 120 and fonts.text_width(text, figure, size, tight) > 700:
                size -= 4
            width = max(fonts.text_width(text, figure, size, tight),
                        self.type.width(label, small)) + 88
            self.record(scene.id, "counter", small if data["label"] else size, text)
            return {"kind": "counter", "value": data["value"], "from": data["from"],
                    "decimals": 0 if float(data["value"]).is_integer() else 1,
                    "prefix": data["prefix"], "suffix": data["suffix"],
                    "label": label, "size": size, "labelSize": small,
                    "rotate": self.angle("stamp"),
                    "box": (width, round(size * 0.86) + (small * 1.1 if data["label"] else 0) + 64)}
        owned = record.get("licence_scope") == "names the product"
        if item.mode == "cutout":
            return {"kind": "image", "mode": "cutout", "src": src, "align": "center", "lines": [],
                    "size": 44, "tone": "volt", "rotate": self.angle("stamp"), "colour": True,
                    "box": (330, 330)}
        photo = item.mode == "photo"
        text, size = self.type.cased(data["text"]), 60 if photo else 132
        lines = sticker_lines(text) if text else []
        limit = 420.0 if photo else 780.0
        while lines and size > 44 and max(
                self.type.width(line, size) for line in lines) > limit:
            size -= 2
        if photo and text:              # the print has one line of margin
            lines = [text]
            while size > 40 and self.type.width(text, size) > limit:
                size -= 2
        if text:
            self.record(scene.id, "sticker", size, text)
        window = self.window()
        return {"kind": "image", "mode": "photo" if photo else "insert", "src": src,
                "align": data["align"], "colour": owned,
                "lines": lines, "size": size,
                # A print on its own colour of ground would melt into it.
                "tone": "volt" if tone != "volt" else "tomato",
                "rotate": self.angle("stamp") if photo else 0.0,
                "box": (620, 470) if photo and owned else (470, 560) if photo else (window["w"], window["h"])}

    def clear_of(self, scene: Scene, item, face: Dict, area: Box, blocked) -> Dict:
        """The largest version of a sticker that finds room beside the text."""
        if item.slot:                   # the plan chose the place: its size stands
            return face
        if face["kind"] == "emoji":
            size = int(face["box"][0])
            tries = [("", side) for side in range(size, EMOJI_FLOOR - 1, -6)]
        else:
            shapes = [item.data["shape"]]
            if shapes == ["burst"]:     # a row too low for a star still takes a stamp
                shapes.append("stamp")
            tries = [(shape, size) for shape in shapes
                     for size in range(face["size"], STICKER_FLOOR - 1, -6)]
        count, turn = len(self.text_metrics), self._turn
        best, least = face, None
        for shape, size in tries:
            if shape:
                del self.text_metrics[count - 1:]
                self._turn = turn - 1
                tried = self.sticker(scene.id, item.data["text"], item.data["tone"],
                                     shape, size=size)
            else:
                tried = dict(face, box=(size, size))
            box = tried["box"]
            _, cost = overlays.place(self.outer(tried, box), area, blocked, grid=STICKER_GRID)
            if least is None or cost < least:
                best, least = tried, cost
            if cost <= 0:
                break
        if best["kind"] == "sticker":
            self.text_metrics[count - 1]["size_px"] = best["size"]
        return best

    def overlay(self, scene: Scene, common: Dict, timed: Sequence[Dict], area: Box,
                obstacles, focus_at=None, mask_at=None) -> None:
        """Place each timed overlay, and make the picture react to it.

        ``obstacles`` maps a pair of frames to weighted rectangles to avoid;
        ``focus_at`` says where the proof is at a frame, for the report, and
        ``mask_at`` where the first private area is, for a stamp put on it.
        """
        placed = []  # type: List[Tuple[int, int, Dict]]
        for entry in timed:
            item = entry.get("overlay")
            face = entry.get("face") or self.draw(scene, item, common["tone"])
            if face is None:
                continue
            at, until = entry["at"], entry["until"]
            blocked = list(obstacles(at, until))
            blocked += [(other, 20.0) for start, end, other in placed
                        if start < until and at < end]
            if item and face["kind"] in ("sticker", "emoji"):
                face = self.clear_of(scene, item, face, area, blocked)
            size = face.pop("box")
            slot = entry.get("slot") or (item.slot if item else None)
            if face["kind"] == "image" and face["mode"] == "insert":
                box, _ = dict(self.window()), 0
            else:
                outer_size = self.outer(face, size)
                spot = mask_at((at + until) // 2) if slot == "mask" and mask_at else None
                if spot:
                    outer = overlays.stuck_on(spot, outer_size, area)
                else:
                    outer, _ = overlays.place(outer_size, area, blocked,
                                              None if slot == "mask" else slot,
                                              STICKER_GRID)
                box = _rect(outer["x"] + (outer["w"] - size[0]) / 2.0,
                            outer["y"] + (outer["h"] - size[1]) / 2.0, size[0], size[1])
                if not entry.get("gone_with_the_cut"):
                    placed.append((at, until, outer))
            common["overlays"].append(dict(face, at=at, until=until, box=box))
            self.event(scene, at, face["kind"])
            self.react(common, face, at)
            focus = focus_at((at + until) // 2) if focus_at else None
            hidden = 0.0
            if focus and focus["w"] * focus["h"] > 0:
                hidden = overlays.overlap(box, focus) / (focus["w"] * focus["h"])
            self.overlay_report.append({
                "scene": scene.id, "kind": face["kind"],
                "text": item.text() if item else " ".join(face.get("lines", [])),
                "from": at, "until": until, "box": box,
                "hides_focus": round(hidden, 3)})

    def react(self, common: Dict, face: Dict, at: int) -> None:
        kind = face["kind"]
        if kind == "sticker" and face["shape"] == "stamp":
            common["shakes"].append(at + 3)
            common["pulses"].append({"at": at + 3, "strength": 0.04})
        elif kind == "counter":
            common["shakes"].append(at + 18)
            common["pulses"].append({"at": at + 18, "strength": 0.04})
        elif kind != "image" or face["mode"] == "photo":
            common["pulses"].append({"at": at + 2, "strength": 0.022})

    def label_overlay(self, scene: Scene, at: int, until: int) -> List[Dict]:
        """The scene's label, as a length of tape that comes and goes."""
        if not scene.label.strip():
            return []
        face = self.sticker(scene.id, scene.label, "paper", "tape",
                            size=max(48, int(self.motion["label"]["size"])),
                            max_width=self.column()["w"] - 60.0)
        self.text_metrics[-1]["role"] = "label"
        return [{"face": face, "at": at, "until": until, "slot": "top-left"}]

    def beats(self, scene: Scene, duration: int, times: Sequence[float],
              earliest: int) -> List[int]:
        """The extra beats this scene needs so that it never goes quiet."""
        fps = float(self.fps)
        found = rhythm.fill([at / fps for at in times], duration / fps, earliest / fps,
                            self.motion.get("event_interval", rhythm.TARGET_GAP))
        return [self.frames(at) for at in found]

    # -- capture / artifact ----------------------------------------------
    def crop_of(self, scene: Scene, size) -> Dict[str, int]:
        if scene.zoom:
            x, y = min(scene.zoom.x, size[0] - 2), min(scene.zoom.y, size[1] - 2)
            return _rect(x, y, min(scene.zoom.w, size[0] - x), min(scene.zoom.h, size[1] - y))
        return _rect(0, 0, size[0], size[1])

    def mask_chips(self, masks: Sequence[Rect], scale: float) -> List[Dict]:
        """Private areas as hatched chips, in media-layer pixels.

        The word is left out of a chip too small to carry it legibly.
        """
        text = MASK_LABEL.get(self.plan.language[:2].lower(), MASK_LABEL["en"])
        chips = []
        for mask in masks:
            box = {"x": round(mask.x * scale, 3), "y": round(mask.y * scale, 3),
                   "w": round(mask.w * scale, 3), "h": round(mask.h * scale, 3)}
            size = min(MASK_LABEL_MAX, int(box["h"] * 0.5))
            width = self.type.width(text, size, 0.0) + size * 0.8
            label = None
            if size >= MASK_LABEL_MIN and width <= box["w"] * 0.7:
                height = size * 1.3
                inset = (box["h"] - height) / 2.0
                label = {"text": text, "size": size, "x": round(box["x"] + inset, 3),
                         "y": round(box["y"] + inset, 3),
                         "w": round(width, 3), "h": round(height, 3)}
            chips.append(dict(box, outset=MASK_OUTSET, radius=MASK_RADIUS, label=label))
        return chips

    def mask_labels(self, masks: Sequence[Rect], scale: float, projection: Dict) -> List[Box]:
        """Where the words on the chips are drawn, for QA to read around."""
        factor = projection["scale"] / scale
        origin = projection["zoom_origin"]
        return [{"x": projection["offset"][0] + (chip["label"]["x"] - origin[0] * scale) * factor,
                 "y": projection["offset"][1] + (chip["label"]["y"] - origin[1] * scale) * factor,
                 "w": chip["label"]["w"] * factor, "h": chip["label"]["h"] * factor}
                for chip in self.mask_chips(masks, scale) if chip["label"]]

    def media(self, source, size, placed: _Layout, masks: Sequence[Rect],
              clicks: Sequence[Dict], start: int, play: int, still: bool,
              highlight: bool) -> Dict:
        layout, crop = placed.layout, placed.crop
        scale = layout["scale"]
        focus = placed.focus
        return {
            "src": source, "kind": "image" if still else "video",
            "trimBefore": start, "playDurationInFrames": play,
            "width": round(size[0] * scale, 3), "height": round(size[1] * scale, 3),
            "offsetX": round(layout["offset_x"] - crop["x"] * scale, 3),
            "offsetY": round(layout["offset_y"] - crop["y"] * scale, 3),
            "masks": self.mask_chips(masks, scale),
            "highlight": ({
                "x": round(focus["x"] - layout["offset_x"] + crop["x"] * scale, 3),
                "y": round(focus["y"] - layout["offset_y"] + crop["y"] * scale, 3),
                "w": round(focus["w"], 3), "h": round(focus["h"], 3)}
                if highlight and focus else None),
            "clicks": list(clicks),
        }

    def capture_scene(self, scene: Scene, common: Dict, span) -> Dict:
        info = ffmpeg.probe(scene.source)
        size = info.display_size()
        if not size:
            raise StageError("%s has no picture" % scene.source)
        duration = common["durationInFrames"]
        still = scene.type == "artifact"
        window = self.window()
        inset = self.hud_bottom() - window["y"]
        strip = self.strip(scene) if still and scene.caption.strip() else None
        hold = MASK_HOLD_FRAMES if scene.masks else 0
        opening = common["opening"]
        until = duration if opening else min(span[1], span[0] + self.frames(2.0))
        headline = self.headline(scene, common, "paper" if common["tone"] == "volt" else "volt",
                                 self.hud_bottom() + 8, until,
                                 size=self.hook_size(scene) if opening and self.look else None,
                                 max_lines=5 if opening and self.look else None)
        top = inset
        if headline and opening:
            top = (self.card_top(common["headline"]) + 20 if self.look
                   else headline["y"] + headline["h"] + 24) - window["y"]
            self.poster(common, headline, window["y"] + top - 20)
        crop, foot = self.crop_of(scene, size), strip["height"] if strip else 0
        placed = self.frame_source(scene.id, size, crop, scene.focus, scene.fit, top, foot,
                                   self.follow(scene, crop, top, foot, still))
        if placed.window["h"] < window["h"]:
            hidden = self.fit_poster(common, placed) if common.get("card") else 0
            inset = 0                   # the HUD is above a short card, not on it
            placed.band = (hidden, placed.window["h"] - (strip["height"] if strip else 0))
        elif placed.focus and common.get("card"):
            inset = top - 20            # what is behind the title may as well be empty
            placed.band = (min(top, placed.window["h"] * 0.65), placed.band[1])
        layout, scale = placed.layout, placed.layout["scale"]

        def in_window(x: float, y: float) -> Dict:
            return {"x": layout["offset_x"] + (x - placed.crop["x"]) * scale,
                    "y": layout["offset_y"] + (y - placed.crop["y"]) * scale}
        clicks = [dict(in_window(click.x, click.y), at=self.frames(click.at))
                  for click in scene.clicks if self.frames(click.at) < duration]

        earliest = max(hold + 2, span[0] + (4 if opening else 6))
        label = self.label_overlay(scene, earliest,
                                   min(span[1], earliest + self.frames(1.6)))
        timed = self.schedule(scene, span, duration, earliest, label)
        times = [entry["at"] for entry in timed] + [click["at"] for click in clicks]
        times += [click["at"] + CLICK_FRAMES for click in clicks]
        times += [span[0]] + [at for at, _, _ in placed.stops[1:]]
        beats = self.beats(scene, duration, times, max(hold, span[0] + 12))
        shots, moves = self.shots_for(placed, beats, clicks, duration, hold, inset, span[0])
        poses = self.shoot(placed, shots, duration, hold, inset)

        moving = {at for at, _ in moves}
        for at, kind in moves:
            if at < duration:
                self.event(scene, at, kind)
                common["pulses"].append({"at": at, "strength": 0.018})
        for beat in beats:
            if beat not in moving:      # a card with nothing to zoom on still hits
                self.event(scene, beat, "punch")
                common["pulses"].append({"at": beat, "strength": 0.045})
        for click in clicks:
            self.event(scene, click["at"], "click")

        masks = [camera_rect(placed, mask) for mask in scene.masks]
        origin = (placed.window["x"], placed.window["y"])

        def focus_at(frame: int) -> Optional[Box]:
            if not placed.focus:
                return None
            return _intersect(camera.on_screen(placed.focus_at(frame),
                                               camera.pose_at(poses, frame),
                                               placed.window["w"], placed.window["h"],
                                               origin), placed.window)

        def mask_at(frame: int) -> Optional[Box]:
            if not masks:
                return None
            return _intersect(camera.on_screen(masks[0], camera.pose_at(poses, frame),
                                               placed.window["w"], placed.window["h"],
                                               origin), placed.window)

        def obstacles(at: int, until: int):
            found = [(focus_at(frame), 1.0) for frame in (at, (at + until) // 2, until)
                     if placed.focus]
            for mask in masks:
                found.append((camera.on_screen(mask, camera.pose_at(poses, (at + until) // 2),
                                               placed.window["w"], placed.window["h"],
                                               origin), 0.5))
            if common["headline"] and at < common["headline"]["until"]:
                found += self.title_air(common["headline"]) + self.card_edge(common)
            if strip:
                found.append((_rect(window["x"], window["y"] + window["h"] - strip["height"],
                                    window["w"], strip["height"]), 20.0))
            found += [({"x": origin[0] + click["x"] - 90, "y": origin[1] + click["y"] - 90,
                        "w": 180, "h": 180}, 6.0)
                      for click in clicks if at - 20 < click["at"] < until + 10]
            return found
        self.overlay(scene, common, timed, self.sticker_area(common), obstacles, focus_at, mask_at)

        if not still:
            common["timecode"] = self.frames(scene.start)
            common["rec"] = True
        play = self.frames(scene.end - scene.start) if not still else duration
        media = self.media(self.staging.add(scene.source), size, placed, scene.masks,
                           [{"at": click["at"],
                             "x": round(click["x"] - layout["offset_x"] + placed.crop["x"] * scale, 3),
                             "y": round(click["y"] - layout["offset_y"] + placed.crop["y"] * scale, 3)}
                            for click in clicks],
                           self.frames(scene.start), max(1, min(play or duration, duration)),
                           # A ring points at something: not at all that is in view.
                           still, not still and not placed.stops)
        entry = self.geometry_entry(scene, placed, duration, scene.masks, scene.fit)
        if placed.stops:
            entry["followed"] = [
                {"at": round(at / float(self.fps), 3), "scale": round(scale * base, 3),
                 "rect": _rect(crop["x"] + (part["x"] - layout["offset_x"]) / scale,
                               crop["y"] + (part["y"] - layout["offset_y"]) / scale,
                               part["w"] / scale, part["h"] / scale)}
                for at, part, base in placed.stops]
        return dict(common, type=scene.type, window=self.window_box(placed.window),
                    media=media, poses=poses, strip=strip)

    def poster(self, common: Dict, headline: Dict, top: int) -> None:
        """Where the picture starts under a look's opening title. The window
        around both is the one measured; the look draws the title on its art."""
        if self.look:
            window = self.window()
            common["card"] = _rect(window["x"], top, window["w"],
                                   window["y"] + window["h"] - top)

    @staticmethod
    def fit_poster(common: Dict, placed: _Layout) -> int:
        """A wide picture is shorter than what the title leaves it: the card is
        the picture then, in the middle of that room, not a half-empty frame.
        Returns the rows of a taller picture that stay under the title."""
        room, height = common["card"], placed.window["h"]
        spare = room["h"] - height
        placed.window["y"] = int(room["y"] + max(0, spare) / 2 + min(0, spare))
        if spare > 0:
            common["card"] = dict(placed.window)
        return max(0, -spare)

    def strip(self, scene: Scene) -> Dict:
        config = self.motion["strip"]
        size = int(config["size"])
        columns = int((self.column()["w"] - 56) / (size * self.type.mono_advance))
        lines = wrap_command(scene.caption, columns)
        self.record(scene.id, "strip", size, scene.caption)
        return {"lines": lines, "size": size,
                "height": int(round(len(lines) * size * 1.3)) + 44}

    def sticker_area(self, common: Optional[Dict] = None) -> Box:
        """Where things may be stuck: the window, below the timecode, and off
        the border of a look's opening card."""
        window = self.window()
        top = self.hud_bottom()
        if common and common.get("card"):
            card = common["card"]
            return _rect(card["x"] + CARD_INSET, top, card["w"] - 2 * CARD_INSET,
                         card["y"] + card["h"] - CARD_INSET / 2 - top)
        return _rect(window["x"] + 6, top, window["w"] - 12,
                     window["y"] + window["h"] - 14 - top)

    def projection(self, placed: _Layout, probe: float, masks: Sequence[Rect] = ()) -> Dict:
        """Source to frame at ``probe`` seconds, in the terms QA checks masks in."""
        window, layout, crop = placed.window, placed.layout, placed.crop
        pose = camera.pose_at(placed.poses, self.frames(probe))
        centre_x, centre_y = window["w"] / 2.0, window["h"] / 2.0
        # The media-layer point drawn at the window's top left corner.
        media_x = centre_x + (0.0 - centre_x - pose["x"]) / pose["scale"]
        media_y = centre_y + (0.0 - centre_y - pose["y"]) / pose["scale"]
        found = {
            "cropped_size": [crop["w"], crop["h"]],
            "scale": round(layout["scale"] * pose["scale"], 6),
            "clip_size": [window["w"], window["h"]],
            "offset": [window["x"], window["y"]],
            "zoom_origin": [
                round(crop["x"] + (media_x - layout["offset_x"]) / layout["scale"], 3),
                round(crop["y"] + (media_y - layout["offset_y"]) / layout["scale"], 3)],
            "sampled_at": round(probe, 4),
            # The timecode and the disclosure are drawn over the picture.
            "covered": [self.hud_strip()],
        }
        found["covered"] += self.mask_labels(masks, layout["scale"], found)
        return found

    def geometry_entry(self, scene: Scene, placed: _Layout, duration: int,
                       masks: Sequence[Rect], fit: str) -> Dict:
        window, poses = placed.window, placed.poses
        focus = None
        if placed.focus:
            whole = camera.on_screen(placed.focus, poses[-1], window["w"], window["h"],
                                     (window["x"], window["y"]))
            seen = _intersect(whole, window)
            focus = _rect(seen["x"], seen["y"], seen["w"], seen["h"])
            focus["visible"] = round(seen["w"] * seen["h"]
                                     / max(1.0, whole["w"] * whole["h"]), 3)
        entry = {
            "scene": scene.id, "type": scene.type,
            "start_time": round(scene.start_time, 3),
            "duration": round(scene.duration, 3),
            "card": dict(window), "content": dict(window),
            "masks": [mask.to_dict() for mask in masks],
            "fit": fit,
            "focus_on_screen": focus,
            "pose_start": {key: round(poses[0][key], 5) for key in ("scale", "x", "y")},
            "pose_end": {key: round(poses[-1][key], 5) for key in ("scale", "x", "y")},
            "projection": self.projection(placed, min(0.5, scene.duration / 2.0), masks),
        }
        self.geometry.append(entry)
        return entry

    # -- terminal --------------------------------------------------------
    def terminal_box(self, scene: Scene, opening: bool) -> Dict:
        """Window rows left for a transcript once the chrome has taken its own."""
        config = self.motion["terminal"]
        window = self.window()
        top = self.hud_bottom() - window["y"]
        if scene.headline.strip():
            probe = {}  # type: Dict
            count = len(self.text_metrics)
            rect = self.headline(scene, probe, "volt", self.hud_bottom() + 8, 0,
                                 size=self.hook_size(scene) if opening else None,
                                 max_lines=5 if opening and self.look else None)
            del self.text_metrics[count:]
            top = rect["y"] + rect["h"] + 14 - window["y"]
            if opening and self.look:
                top = (self.card_top(probe["headline"]) - window["y"]
                       + int(config["padding_y"]))
        elif scene.label.strip():
            top += 96
        return {"top": top, "w": window["w"] - 2 * int(config["padding_x"]),
                "h": window["h"] - top - int(config["padding_y"])}

    def fit_transcript(self, scene: Scene, force: Optional[int] = None) -> Dict:
        opening = scene is self.plan.scenes[0]
        box, config = self.terminal_box(scene, opening), self.motion["terminal"]

        def fitted(settings: Dict) -> Dict:
            return fit_terminal_block(
                [render_module.terminal_text(line) for line in scene.lines],
                box["w"], box["h"], settings, force,
                [index for index, line in enumerate(scene.lines) if line.kind == "command"])
        if self.look and opening and not force:
            # A narrow face keeps a long command on one line, too small for a poster.
            floor = int(math.ceil(HOOK_ADVANCE / float(config["mono_advance"])))
            if int(config["min_font_size"]) < floor <= int(config["max_font_size"]):
                found = fitted(dict(config, min_font_size=floor))
                if found["fits"]:
                    return found
        return fitted(config)

    def terminal_size(self) -> int:
        """One type size for every terminal: a cut must not change the scale."""
        if self._terminal_size is None:
            sizes = [self.fit_transcript(scene)["font_size"]
                     for scene in self.plan.scenes if scene.type == "terminal"
                     # On a look's poster the transcript is a detail, at its own size.
                     and not (self.look and scene is self.plan.scenes[0]
                              and scene.headline.strip())]
            self._terminal_size = min(sizes or [self.motion["terminal"]["max_font_size"]])
        return self._terminal_size

    def hero_sizes(self, scene: Scene, rows: Sequence[Dict], font: int,
                   line_height: int, box: Dict) -> List[int]:
        """A short result is what the transcript was run for: set it bigger.

        Only into room the transcript leaves empty, and never a line that had
        to be broken. Everything else keeps the one size of the video.
        """
        advance = float(self.motion["terminal"]["mono_advance"])
        pieces = [row["line"] for row in rows]
        spare = float(box["h"] - line_height * len(rows))
        sizes = [font] * len(rows)
        for index, row in enumerate(rows):
            if scene.lines[row["line"]].kind != "result" or pieces.count(row["line"]) > 1:
                continue
            room = (box["w"] - 24) / (max(1, len(row["text"])) * advance)
            size = int(min(room, font * MAX_HERO, (line_height + spare * 0.6) / 1.36))
            if size >= font * 1.12:
                sizes[index] = size
                spare -= max(0.0, size * 1.36 - line_height)
        return sizes

    def terminal_scene(self, scene: Scene, common: Dict, span) -> Dict:
        config = self.motion["terminal"]
        window = self.window()
        duration = common["durationInFrames"]
        opening = common["opening"]
        alone = opening and self.look and scene.headline.strip()
        fitted = self.fit_transcript(scene, None if alone else self.terminal_size())
        if not fitted["fits"]:
            raise StageError(
                "terminal scene %s does not fit above the caption band at the %d px "
                "floor: %d rows of up to %d characters. Split it into two scenes or "
                "shorten the lines."
                % (scene.id, fitted["font_size"], len(fitted["rows"]),
                   max(len(row["text"]) for row in fitted["rows"])))
        self.headline(scene, common, "paper" if common["tone"] == "volt" else "volt",
                      self.hud_bottom() + 8, duration,
                      size=self.hook_size(scene) if opening else None,
                      max_lines=5 if opening and self.look else None)
        box = self.terminal_box(scene, opening)
        rows, font = fitted["rows"], fitted["font_size"]
        line_height = min(int(font * 2.0), max(fitted["line_height"], box["h"] // len(rows)))
        sizes = self.hero_sizes(scene, rows, font, line_height, box)
        heights = [max(line_height, int(round(size * 1.36))) if size > font else line_height
                   for size in sizes]
        block = sum(heights)
        tops = [sum(heights[:index]) for index in range(len(rows))]
        # Rows are laid out from the top like a real session; a short one is
        # brought down towards the middle so the window is not empty below it.
        offset = int((box["h"] - block) * 0.42)
        if alone:                       # the card hugs its rows, on the window's bottom edge
            offset = box["h"] - block
            self.poster(common, common["headline"]["rect"],
                        window["y"] + box["top"] + offset - int(config["padding_y"]))

        reveals = render_module.terminal_reveals(scene)
        props_rows = []  # type: List[Dict]
        ground = 0 if opening else span[0]
        for index, row in enumerate(rows):
            line = scene.lines[row["line"]]
            at = self.frames(reveals[row["line"]]) + (0 if opening else ground // 2)
            typed = line.kind == "command"
            if props_rows:
                before = props_rows[-1]
                wait = (int(math.ceil(len(before["text"]) / TYPING_SPEED))
                        if before["typed"] else 3)
                at = max(at, before["at"] + (wait if rows[index - 1]["line"] == row["line"]
                                             or before["typed"] else 1))
            props_rows.append({"text": row["text"], "kind": line.kind,
                               "at": min(at, duration - 2), "typed": typed,
                               "size": sizes[index], "top": tops[index],
                               "height": heights[index]})
        for index, row in enumerate(props_rows):
            self.event(scene, row["at"], "type" if row["typed"] else "row")
            if row["kind"] == "result":
                common["pulses"].append({"at": row["at"] + 4, "strength": 0.03})
        self.record(scene.id, "terminal", font,
                    max((row["text"] for row in rows), key=len))

        advance = float(config["mono_advance"])
        rects = [_rect(window["x"] + int(config["padding_x"]),
                       window["y"] + box["top"] + offset + row["top"],
                       len(row["text"]) * advance * row["size"], row["height"])
                 for row in props_rows]
        earliest = span[0] + 6
        label = self.label_overlay(scene, 4 if opening else earliest,
                                   duration if opening else span[1])
        timed = self.schedule(scene, span, duration, earliest, label)
        times = [entry["at"] for entry in timed] + [row["at"] for row in props_rows]
        beats = self.beats(scene, duration, times, span[0] + 12)
        for beat in beats:
            self.event(scene, beat, "punch")
            common["pulses"].append({"at": beat, "strength": 0.045})

        def obstacles(at: int, until: int):
            found = [(rect, 3.0) for rect, row in zip(rects, props_rows)
                     if row["at"] < until and row["text"].strip()]
            if common["headline"]:
                found += self.title_air(common["headline"]) + self.card_edge(common)
            return found

        ink = _rect(min(rect["x"] for rect in rects), rects[0]["y"],
                    max(rect["w"] for rect in rects), block)
        self.overlay(scene, common, timed, self.sticker_area(common), obstacles, lambda _: ink)
        self.geometry.append({
            "scene": scene.id, "type": scene.type,
            "start_time": round(scene.start_time, 3), "duration": round(scene.duration, 3),
            "card": dict(window), "content": dict(window), "ink": ink,
            "font_size": font, "rows": len(rows), "fits": True,
        })
        return dict(common, type="terminal", window=self.window_box(window),
                    fontSize=font, rows=props_rows,
                    paddingX=int(config["padding_x"]), paddingY=box["top"] + offset,
                    innerHeight=max(block, box["h"] - offset))

    # -- split and versus ------------------------------------------------
    def panel_still(self, scene: Scene, index: int, panel) -> Path:
        """Freeze one panel's source frame, its private areas already filled.

        The fill is baked in rather than drawn on top: the staged file itself
        no longer holds what the plan asked to hide.
        """
        name = "split-%s-%d.png" % (scene.id, index)
        destination = self.work / name
        if not destination.is_file():
            fills = [render_module.drawbox(mask.x, mask.y, mask.w, mask.h,
                                           render_module.hex_to_ffmpeg(
                                               self.preset["colours"]["mask"]))
                     for mask in panel.masks]
            seek = ["-ss", "%.3f" % panel.at] if panel.at > 0 else []
            ffmpeg.ffmpeg(seek + ["-i", str(panel.source)]
                          + (["-vf", ",".join(fills)] if fills else [])
                          + ["-frames:v", "1", "-update", "1", name], cwd=self.work)
        if not destination.is_file():
            raise StageError("could not freeze panel %d of scene %s" % (index, scene.id))
        return destination

    def stamp_face(self, scene: Scene, text: str) -> Dict:
        style = theme.stamp_style(text)
        return self.sticker(scene.id, text, style["tone"], style["shape"], size=128)

    def versus_scene(self, scene: Scene, common: Dict, span) -> Dict:
        """Before, the Cut, after. See ``VersusScene.tsx``."""
        duration = common["durationInFrames"]
        window, column = self.window(), self.column()
        before, after = scene.panels
        steady = common["steady"]
        cut_at = min(self.frames(VERSUS_CUT_AT), int(duration * 0.45))
        cut_done = cut_at + VERSUS_CUT_FRAMES

        # -- the raw frame, whole, on Tomato
        still = self.panel_still(scene, 0, before)
        size = ffmpeg.probe(still).display_size()
        headline = self.headline(scene, common, "ink", self.hud_bottom() + 8, cut_done + 30,
                                 size=min(150, self.hook_size(scene)) if common["opening"]
                                 else HOOK_SIZE, max_lines=3)
        top = (self.card_top(common["headline"], poster=False) if headline
               else self.hud_bottom() + 60)
        room = _rect(column["x"] + 40, top, column["w"] - 80,
                     window["y"] + window["h"] - 14 - top)
        scale = min(room["w"] / float(size[0]), room["h"] / float(size[1]))
        width, height = size[0] * scale, size[1] * scale
        box = _rect(room["x"] + (room["w"] - width) / 2.0,
                    room["y"] + (room["h"] - height) / 2.0, width, height)
        rotate = 0.0 if self.look or steady or height > 1.2 * width else -2.5
        raw = {"src": self.staging.adopt(still, still.name), "kind": "image",
               "trimBefore": 0, "playDurationInFrames": duration,
               "width": box["w"], "height": box["h"], "offsetX": 0, "offsetY": 0,
               "masks": self.mask_chips(before.masks, scale),
               "highlight": None, "clicks": []}

        # -- the same frame, finished
        info = ffmpeg.probe(after.source)
        after_size = info.display_size()
        moving = bool(info.duration and info.duration > 0.2)
        crop = _rect(0, 0, after_size[0], after_size[1])
        inset = self.hud_bottom() - window["y"]
        placed = self.frame_source(scene.id, after_size, crop, after.focus, "fill", inset, 0)
        first = self.pose(placed, max(1.0, placed.base * 0.8), None, inset)
        landed = self.pose(placed, placed.base, None, inset)
        tight = self.pose(placed, placed.base * 1.08, None, inset)
        punch = min(duration - 8, cut_done + 12)
        # With something to hide, the finished frame lands still and stays so
        # until its mask has been read back; the punch comes after.
        probe = cut_done + 3
        shots = [camera.Shot(cut_at + 4, landed["scale"], landed["x"], landed["y"]),
                 camera.Shot(punch, tight["scale"], tight["x"], tight["y"])]
        if after.masks:
            punch = max(punch, probe + 3)
            shots = [camera.Shot(0, landed["scale"], landed["x"], landed["y"]),
                     camera.Shot(punch, tight["scale"], tight["x"], tight["y"])]
        else:
            shots.insert(0, camera.Shot(0, first["scale"], first["x"], first["y"], 0.0))
        self.shoot(placed, shots, duration, probe + 1 if after.masks else 0, inset)
        start = max(0, self.frames(after.at) - cut_at)
        if moving:
            source = self.staging.add(after.source)
        else:
            frozen = self.panel_still(scene, 1, after)
            source = self.staging.adopt(frozen, frozen.name)
        clean = self.media(source, after_size, placed, after.masks, [],
                           start, duration, not moving, False)

        self.event(scene, cut_at, "cut")
        self.event(scene, punch, "punch")
        common["pulses"].append({"at": punch, "strength": 0.03})
        common["shakes"].append(cut_done - 2)
        self.record(scene.id, "sticker", 128)

        def focus_at(frame: int) -> Optional[Box]:
            if frame < cut_at:
                return dict(box)
            if not placed.focus:
                return None
            return _intersect(camera.on_screen(placed.focus,
                                               camera.pose_at(placed.poses, frame),
                                               window["w"], window["h"],
                                               (window["x"], window["y"])), window)

        def obstacles(at: int, until: int):
            found = [(focus_at(at if at < cut_at else (at + until) // 2) or window, 1.0)]
            if common["headline"] and at < cut_at:
                found += self.title_air(common["headline"])
            return found
        names = (before.label.strip() or "AVANT", after.label.strip() or "APRÈS")
        latest = span[1]
        extra = [
            {"face": self.stamp_face(scene, names[0]), "at": 0 if steady else 3,
             "until": cut_done + 20, "slot": "bottom-right", "gone_with_the_cut": True},
            {"face": self.stamp_face(scene, names[1]), "at": cut_at + 6,
             "until": duration + 10, "slot": "bottom-right"},
        ]
        if steady:                      # the stamp lands before QA looks
            extra[0]["at"] = 0
        timed = self.schedule(scene, (0, latest), duration, cut_done + 4, extra)
        self.overlay(scene, common, timed, self.sticker_area(), obstacles, focus_at)
        if steady:
            # Half a second in, a mask is read back from the raw frame, then
            # again from the finished one.
            quiet = probe if after.masks else min(16, cut_at) - 1
            common["pulses"] = [p for p in common["pulses"] if p["at"] > quiet]
            common["shakes"] = [at for at in common["shakes"] if at > quiet]

        entry = self.geometry_entry(scene, placed, duration, after.masks, "fill")
        entry["panels"] = [panel.to_dict() for panel in scene.panels]
        entry["cut_at"] = round(cut_at / float(self.fps), 3)
        if after.masks:
            entry["also"] = [{"masks": entry["masks"],
                              "projection": self.projection(placed, probe / float(self.fps),
                                                            after.masks)}]
        entry["masks"] = [mask.to_dict() for mask in before.masks]
        entry["projection"] = {
            "cropped_size": list(size), "scale": round(scale, 6),
            "clip_size": [box["w"], box["h"]], "offset": [box["x"], box["y"]],
            "zoom_origin": [0, 0],
            "sampled_at": round(min(0.5, scene.duration / 2.0), 4)}
        entry["projection"]["covered"] = self.mask_labels(before.masks, scale,
                                                          entry["projection"])
        common["timecode"] = self.frames(before.at)
        common["rec"] = True
        return dict(common, type="versus", window=self.window_box(window),
                    before={"media": raw, "box": box, "rotate": rotate,
                            "tone": common["tone"] if self.look else "tomato"},
                    after=clean, poses=placed.poses, cutAt=cut_at,
                    cutFrames=VERSUS_CUT_FRAMES)

    def split_scene(self, scene: Scene, common: Dict, span) -> Dict:
        """Two stills, one above the other, that share the window's height."""
        duration = common["durationInFrames"]
        window = self.window()
        until = min(span[1], span[0] + self.frames(2.0))
        self.headline(scene, common, "volt", self.hud_bottom() + 8, until)
        gap = int(self.motion["split_gap"])
        height = (window["h"] - gap) // 2
        panels, extra, boxes = [], [], []
        for index, panel in enumerate(scene.panels):
            slot = _rect(window["x"], window["y"] + index * (height + gap),
                         window["w"], height)
            still = self.panel_still(scene, index, panel)
            size = ffmpeg.probe(still).display_size()
            crop = _rect(0, 0, size[0], size[1])
            fill = max(slot["w"] / float(size[0]), slot["h"] / float(size[1]))
            scale = min(slot["w"] / float(size[0]), slot["h"] / float(size[1]))
            if panel.fit == "fill":
                scale = fill
                if panel.focus:
                    scale = max(fill, min(fill * MAX_POSE_SCALE,
                                          slot["w"] * FOCUS_FILL / panel.focus.w,
                                          slot["h"] * FOCUS_FILL / panel.focus.h))
            layout = camera.media_layout(slot["w"], slot["h"], crop, panel.fit, scale)
            offset = [layout["offset_x"], layout["offset_y"]]
            if panel.focus and panel.fit == "fill":
                for axis, (at, span_, extent, full) in enumerate((
                        (panel.focus.x, panel.focus.w, slot["w"], size[0] * scale),
                        (panel.focus.y, panel.focus.h, slot["h"], size[1] * scale))):
                    offset[axis] = min(0.0, max(
                        extent - full, extent / 2.0 - (at + span_ / 2.0) * scale))
            card = slot
            if panel.fit == "contain":  # the card is the picture, not its margins
                card = _rect(slot["x"] + offset[0], slot["y"] + offset[1],
                             size[0] * scale, size[1] * scale)
                offset = [0.0, 0.0]
            panels.append({
                "window": self.window_box(card),
                "media": {"src": self.staging.adopt(still, still.name), "kind": "image",
                          "trimBefore": 0, "playDurationInFrames": duration,
                          "width": round(size[0] * scale, 3),
                          "height": round(size[1] * scale, 3),
                          "offsetX": round(offset[0], 3), "offsetY": round(offset[1], 3),
                          "masks": self.mask_chips(panel.masks, scale),
                          "highlight": None, "clicks": []}})
            boxes.append(card)
            if panel.label.strip():
                face = self.sticker(scene.id, panel.label, **theme.stamp_style(panel.label))
                extra.append({"face": face, "at": span[0] + 6 + index * 16,
                              "until": span[1],
                              "area": card})
        earliest = max(span[0] + 6, MASK_HOLD_FRAMES + 2 if common["steady"] else 0)
        if common["steady"]:
            for entry in extra:
                entry["at"] = max(entry["at"], earliest)
        timed = self.schedule(scene, span, duration, earliest, extra)
        beats = self.beats(scene, duration, [entry["at"] for entry in timed], span[0] + 12)
        for beat in beats:
            self.event(scene, beat, "punch")
            common["pulses"].append({"at": beat, "strength": 0.045})
        self.overlay(scene, common, [entry for entry in timed if "area" not in entry],
                     self.sticker_area(), lambda at, until: [(box, 0.2) for box in boxes])
        for entry in timed:
            if "area" in entry:
                card = entry["area"]
                area = _rect(card["x"] + 10, card["y"] + 60, card["w"] - 20, card["h"] - 70)
                self.overlay(scene, common, [dict(entry, slot="bottom-right")], area,
                             lambda at, until: [])
        content = _rect(min(box["x"] for box in boxes), boxes[0]["y"],
                        max(box["w"] for box in boxes),
                        boxes[-1]["y"] + boxes[-1]["h"] - boxes[0]["y"])
        self.geometry.append({
            "scene": scene.id, "type": "split",
            "start_time": round(scene.start_time, 3), "duration": round(scene.duration, 3),
            "card": content, "content": content, "focus_on_screen": content,
            "panels": [panel.to_dict() for panel in scene.panels],
            "panel_cards": boxes, "masks": [],
        })
        return dict(common, type="split", panels=panels)

    # -- title / end card ------------------------------------------------
    def pill(self, scene: Scene, width: int) -> Dict:
        """The command, in the largest mono that keeps its arguments whole."""
        config = self.motion["subtitle"]
        minimum, size = int(config["min_size"]), int(config["size"])
        usable = width - 88
        text, advance = scene.subtitle.strip(), self.type.mono_advance
        for limit in (1, 2, 3):         # the fewest lines a legal size allows
            for chosen in range(size, minimum - 1, -1):
                lines = wrap_command(text, int(usable / (chosen * advance)))
                if len(lines) <= limit and max(map(len, lines)) * chosen * advance <= usable:
                    break
            else:
                continue
            break
        size = chosen
        line_height = int(round(size * 1.34))
        self.record(scene.id, "subtitle", size, text)
        return {"lines": lines, "size": size, "lineHeight": line_height,
                "rect": _rect(0, 0, width, len(lines) * line_height + 72)}

    def title_scene(self, scene: Scene, common: Dict, span) -> Dict:
        config = self.motion["title"]
        column = self.column()
        duration = common["durationInFrames"]
        cta = scene.type == "cta"
        if cta and self.look:
            return self.end_card(scene, common, span)
        left, width = column["x"] + 44, column["w"] - 88
        top, bottom = self.hud_bottom() + 34, self.caption_band()["top"] - 28

        pill = self.pill(scene, width) if cta and scene.subtitle.strip() else None
        mark_h = 104 if cta else 0
        burst = 380 if cta else 0       # the sticker's own corner, bottom right
        # Words are set as separate blocks a fifth of an em apart.
        gap = max(0.0, self.type.title_gap - fonts.text_width(
            " ", self.faces["display"], self.scale["display"], self.type.tracking))
        room = (bottom - top - burst
                - (pill["rect"]["h"] + 60 if pill else 0))
        size = int(config["size"]) + 2
        # Over a photograph every line is printed on its own strip.
        backed = any(item.mode == "background" for item in scene.overlays)
        while True:
            size -= 2
            lines, chosen = fonts.fit_runs(
                self.runs(scene.title, scene.accent.get("title", "")),
                width - size * (0.42 if backed else 0.1) - gap * size * 3, size, int(config["min_size"]),
                int(config["max_lines"]), self.type.tracking, self.scale, self.faces)
            line_height = int(round(chosen * ((1.16 if backed else 1.02) if not self.look
                                              else self.type.leading + (0.14 if backed else 0))))
            if len(lines) * line_height <= room or size <= int(config["min_size"]):
                break
        block = len(lines) * line_height
        free = max(0, room - block)
        title_top = top + (int(free * 0.28) if cta else int((bottom - top - block) * 0.42))
        self.record(scene.id, "title", chosen, scene.title)
        title = {"lines": _as_props(lines), "size": chosen, "lineHeight": line_height,
                 "rect": _rect(left, title_top, width, block)}

        for index in range(len(lines)):
            # An opening title is already there: frame 0 is TikTok's preview.
            self.event(scene, 0 if common["opening"] else index * 4 + 6, "impact")
        blocks = self.title_air(title)
        extra = []  # type: List[Dict]
        wordmark = mark = None
        cursor = title_top + block
        if pill:
            at = 12 + 4 * len(lines)
            pill["at"] = at
            pill["rect"] = _rect(left - 8, cursor + 56 + int(free * 0.2), width + 4,
                                 pill["rect"]["h"])
            blocks.append((pill["rect"], 20.0))
            self.event(scene, at, "pill")
            self.event(scene, at + 4, "type")
            common["pulses"].append({"at": at + 2, "strength": 0.03})
            cursor = pill["rect"]["y"] + pill["rect"]["h"]
        if cta:
            at = (pill["at"] if pill else 12) + 12
            signature = endcard.of(self.plan)["signature"]
            if signature == "democut":
                mark_w = int(round(mark_h * 841 / 196.0))
                wordmark = dict(_rect(left, bottom - mark_h - 8, mark_w, mark_h), at=at + 8)
            elif signature == "brand":
                # The burst is DemoCut's gesture: a brand gets the whole width, and
                # its address a flat label above the logo.
                mark = self.brand_mark(scene, _rect(left, bottom - burst + 170, width,
                                                    burst - 178), at + 8, low=True)
            signed = wordmark or (mark and mark["rect"])
            if signed:
                blocks.append((_rect(left, signed["y"] - 36, signed["w"], signed["h"] + 36), 20.0))
                self.event(scene, at + 8, "impact")
            link = endcard.link(self.plan).upper()
            if link:
                style = theme.stamp_style("LIEN EN BIO")
                face = (self.sticker(scene.id, link, style["tone"], "tape", size=64,
                                     max_width=width) if mark else
                        self.sticker(scene.id, link, style["tone"], style["shape"], size=86))
                extra.append({"face": face, "at": at, "until": duration + 10,
                              "slot": None if mark else "bottom-right"})
        elif scene.subtitle.strip():
            face = self.sticker(scene.id, scene.subtitle, "ink", "tape", size=64,
                                max_width=width)
            face["rotate"] = -2.0
            self.text_metrics[-1]["role"] = "subtitle"
            extra.append({"face": face, "at": 12, "until": duration + 10,
                          "slot": "bottom"})

        earliest = max(8 if common["opening"] else span[0] + 4, 8)
        timed = self.schedule(scene, span, duration, earliest, extra)
        times = [entry["at"] for entry in timed]
        times += [pill["at"], pill["at"] + 6] if pill else []
        for beat in self.beats(scene, duration, times, span[0] + 12):
            self.event(scene, beat, "punch")
            common["pulses"].append({"at": beat, "strength": 0.035})
        self.overlay(scene, common, timed, self.sticker_area(),
                     lambda at, until: blocks)

        background = self.background(scene)
        self.geometry.append({
            "scene": scene.id, "type": scene.type,
            "start_time": round(scene.start_time, 3), "duration": round(scene.duration, 3),
            "card": None, "content": None})
        return dict(common, type=scene.type, title=title, pill=pill, wordmark=wordmark,
                    mark=mark, repo=self.plan.repo, background=background)

    def brand_mark(self, scene: Scene, room: Dict, at: int, low: bool = False) -> Dict:
        """A brand's logo in ``room``, or its name where it has none."""
        card = endcard.of(self.plan)
        if card["logo"]:
            facts = endcard.logo_facts(card["logo"])
            size = endcard.fitted(facts, room["w"], room["h"])
            top = room["y"] + (room["h"] - size["h"]) * (1.0 if low else 0.5)
            return {"at": at, "rect": _rect(room["x"], top, size["w"], size["h"]),
                    "src": self.staging.add(card["logo"]), "plate": facts["plate"],
                    "pad": size["pad"], "text": "", "size": 0}
        size = 120
        while size > 40 and fonts.runs_width([(card["name"], "display")], size,
                                             self.type.tracking, self.scale,
                                             self.faces) > room["w"]:
            size -= 2
        height = int(size * 1.1)
        self.record(scene.id, "mark", size, card["name"])
        return {"at": at, "rect": _rect(room["x"], room["y"] + room["h"] - height, room["w"],
                                        height),
                "src": None, "plate": None, "pad": 0, "text": card["name"], "size": size}

    def background(self, scene: Scene) -> Optional[Dict]:
        """The photograph a title is printed over."""
        found = None
        for item in scene.overlays:
            if item.mode == "background" and self.library:
                from democut import web_assets
                record = self.library.cached(web_assets.request_of(item))
                if record:
                    found = {"src": self.staging.add(self.library.path(record)),
                             "align": item.data["align"]}
        return found

    def fit_block(self, runs, width: float, room: float, largest: int, smallest: int,
                  max_lines: int) -> Tuple[List, int, int]:
        """The largest setting of ``runs`` that keeps to ``width`` and ``room``."""
        size = largest + 2
        while True:
            size -= 2
            lines, chosen = fonts.fit_runs(runs, width - size * 0.1, size, smallest, max_lines,
                                           self.type.tracking, self.scale, self.faces)
            line_height = int(round(chosen * self.type.leading))
            if len(lines) * line_height <= room or size <= smallest:
                return lines, chosen, line_height

    def end_card(self, scene: Scene, common: Dict, span) -> Dict:
        """A look's end card: the plan's line, then the name, over one command."""
        config, column = self.motion["title"], self.column()
        duration = common["durationInFrames"]
        left, width = column["x"] + 44, column["w"] - 88
        top, bottom = self.hud_bottom() + 34, self.caption_band()["top"] - 36
        pill = self.pill(scene, width) if scene.subtitle.strip() else None
        if pill:
            pill["at"] = 12
            pill["rect"] = _rect(left, bottom - pill["rect"]["h"], width, pill["rect"]["h"])
            bottom = pill["rect"]["y"] - 44
        room = bottom - top

        lines, size, line_height = self.fit_block(
            self.runs(scene.title, scene.accent.get("title", "")), width, room,
            int(config["size"]), int(config["min_size"]), int(config["max_lines"]))
        block = len(lines) * line_height
        self.record(scene.id, "title", size, scene.title)
        title = {"lines": _as_props(lines), "size": size, "lineHeight": line_height,
                 "rect": _rect(left, top + (room - block) * 0.4, width, block)}

        turn = max(self.frames(OUTRO_MIN), int(duration * OUTRO_SHARE))
        link_size = 76
        card = endcard.of(self.plan)
        link = self.type.cased(endcard.link(self.plan))
        while self.type.width(link, link_size) > width * 0.72:
            link_size -= 2
        link_h = int(link_size * 1.7) if link else 0
        # The name it closes on is the project's, or the brand that signs it.
        signed = card["name"] if card["signature"] == "brand" else self.plan.project
        logo = card["signature"] == "brand" and card["logo"]
        names = [[(self.type.cased(word), "accent" if index else "display")]
                 for index, word in enumerate(name_lines(signed))]
        name_size = min(OUTRO_SIZE, int((room - link_h - 30) / (len(names) * self.type.leading)))
        while name_size > 90 and max(
                fonts.runs_width(line, name_size, self.type.tracking, self.scale, self.faces)
                for line in names) > width - name_size * 0.06:
            name_size -= 2
        name_height = int(round(name_size * self.type.leading))
        name_block = name_height * len(names)
        name_top = top + int((room - link_h - 30 - name_block) * 0.4)
        mark = None
        if logo:
            mark = self.brand_mark(scene, _rect(left, top, width * 0.86,
                                                min(LOGO_ROOM, room - link_h - 30)), turn)
            mark["rect"]["y"] = round(top + (room - link_h - 30 - mark["rect"]["h"]) * 0.4, 1)
        outro = {"at": turn, "lines": [] if logo else _as_props(names), "size": name_size,
                 "lineHeight": name_height, "rect": _rect(left, name_top, width, name_block),
                 "link": {"text": link, "size": link_size, "at": turn + 10,
                          "rect": _rect(left, bottom - link_h,
                                        self.type.width(link, link_size) + link_size * 1.1,
                                        link_h)} if link else None}
        if not logo:
            self.record(scene.id, "title", name_size, signed)
            if len(names) == 2 and is_democut(signed):
                run, role = outro["lines"][1][0], names[1][0][1]
                run["cut"] = dict(cut_stroke(run["text"], self.faces[role],
                                             name_size * self.scale[role], name_height,
                                             self.look["tones"][common["tone"]]), at=turn + 16)
        if link:
            self.record(scene.id, "sticker", link_size, link)

        for index in range(len(lines)):
            self.event(scene, 0 if common["opening"] else index * 4 + 6, "impact")
        if pill:
            self.event(scene, pill["at"], "pill")
            self.event(scene, pill["at"] + 4, "type")
            common["pulses"].append({"at": pill["at"] + 2, "strength": 0.03})
        self.event(scene, turn, "impact")
        if link:
            self.event(scene, turn + 10, "pill")
        common["pulses"].append({"at": turn, "strength": 0.04})

        # What is stuck beside the line leaves with it, after it has been seen.
        timed = self.schedule(scene, span, turn, max(8, span[0] + 4))
        for entry in timed:
            entry["until"] = min(entry["until"], turn - STICKER_PEEL)
            entry["at"] = max(8, min(entry["at"], entry["until"] - self.frames(END_STICKER_MIN)))
        times = [entry["at"] for entry in timed] + [turn, turn + 10]
        for beat in self.beats(scene, duration, times + [12, 18], span[0] + 12):
            self.event(scene, beat, "punch")
            common["pulses"].append({"at": beat, "strength": 0.035})
        blocks = self.title_air(title) + ([(pill["rect"], 20.0)] if pill else [])
        self.overlay(scene, common, timed, self.sticker_area(), lambda at, until: blocks)
        self.geometry.append({
            "scene": scene.id, "type": scene.type,
            "start_time": round(scene.start_time, 3), "duration": round(scene.duration, 3),
            "card": None, "content": None})
        return dict(common, type=scene.type, title=title, pill=pill, wordmark=None,
                    mark=mark, outro=outro, repo=self.plan.repo, background=self.background(scene))

    # -- cover -----------------------------------------------------------
    def cover(self, scene: Scene, tone: str) -> Dict:
        """The hook as a poster: read at a glance in a grid of thumbnails.

        TikTok's grid keeps the middle of the frame, and its action rail does
        not exist there, so the type may use the full width of the safe area.
        The proof's card is a placeholder until :func:`cover_card` knows the
        picture that goes in it.
        """
        name = "title" if scene.title.strip() else "headline"
        text = (getattr(scene, name) or scene.voice or self.plan.project).strip()
        safe = _rect(COVER_MARGIN, COVER_MARGIN, self.width - 2 * COVER_MARGIN,
                     self.height - 2 * COVER_MARGIN)
        top, width, room = 250, safe["w"], 760
        # Under the line where the grid of a profile cuts the picture, like the title.
        chip = self._cover_number(_rect(safe["x"], top, safe["w"], COVER_NUMBER["height"]))
        if chip:
            top, room = top + COVER_NUMBER["step"], room - COVER_NUMBER["step"]
        size = COVER_SIZE + 2
        while True:
            size -= 2
            # Words are set as blocks a fifth of an em apart.
            lines, chosen = fonts.fit_runs(
                self.runs(text, scene.accent.get(name, "")),
                width - (size * 0.12 + 44 if self.look else size * 0.5), size,
                COVER_LOOK_MIN_SIZE if self.look else COVER_MIN_SIZE, 5, self.type.tracking, self.scale, self.faces)
            line_height = int(round(chosen * (self.type.leading if self.look else 1.0)))
            if len(lines) * line_height <= room or size <= COVER_MIN_SIZE:
                break
        block = len(lines) * line_height
        # The marker behind the accent word overhangs it, and leans.
        overhang = int(math.ceil(chosen * 0.12)) if scene.accent.get(name) else 0
        if self.look:                   # a plate, a shadow or an outline goes all round
            overhang = max(overhang, 24)
        extra = 0.0 if self.look else TITLE_GAP
        widest = max(fonts.runs_width(line, chosen, self.type.tracking, self.scale, self.faces)
                     + extra * chosen * (len(line) - 1) for line in lines)
        bottom = top + block + 60
        area = _rect(safe["x"], bottom, safe["w"], safe["y"] + safe["h"] - bottom)
        window = self.window()
        return {"tone": tone, "src": None, "episode": chip,
                "title": {"lines": _as_props(lines), "size": chosen, "lineHeight": line_height,
                          "rect": _rect(safe["x"] + overhang, top,
                                        math.ceil(widest) + overhang, block)},
                "area": area, "card": cover_card(area, window["w"], window["h"])}

    def _cover_number(self, room: Box) -> Optional[Dict]:
        """The chip over the title, with the name of the series when there is room."""
        number, size = episode.mark(self.plan, True), COVER_NUMBER["size"]
        if not number:
            return None
        named = "%s \u00b7 %s" % (self.plan.episode["series"].upper(), number)
        for text in (named, number) if self.plan.episode["series"] else (number,):
            width = int(math.ceil(fonts.text_width(text, self.type.plain, size))) + 2 * 24
            if width <= room["w"] - 24:
                break
        return {"text": text, "size": size, "rect": _rect(room["x"], room["y"], width, room["h"])}


def cover_extent(card: Box) -> Box:
    """What the leaning card covers, its paper ring and its shadow included."""
    angle = math.radians(-COVER_TILT)
    centre_x, centre_y = card["x"] + card["w"] / 2.0, card["y"] + card["h"] / 2.0
    corners = [(dx * math.cos(angle) - dy * math.sin(angle),
                dx * math.sin(angle) + dy * math.cos(angle))
               for dx in (-card["w"] / 2.0 - COVER_EDGE["left"],
                          card["w"] / 2.0 + COVER_EDGE["right"])
               for dy in (-card["h"] / 2.0 - COVER_EDGE["top"],
                          card["h"] / 2.0 + COVER_EDGE["bottom"])]
    left, top = min(x for x, _ in corners), min(y for _, y in corners)
    return {"x": centre_x + left, "y": centre_y + top,
            "w": max(x for x, _ in corners) - left, "h": max(y for _, y in corners) - top}


def cover_card(area: Box, width: float, height: float) -> Dict[str, int]:
    """The largest card of a picture's shape that stays, leaning, in ``area``."""
    for wide in range(int(area["w"]), 99, -2):
        card = _rect(0, 0, wide, int(wide * height / float(width)))
        extent = cover_extent(card)
        if extent["w"] <= area["w"] - 2 and extent["h"] <= area["h"] - 2:
            break
    return _rect(int(math.ceil(area["x"] + (area["w"] - extent["w"]) / 2.0 - extent["x"])),
                 int(math.ceil(area["y"] + (area["h"] - extent["h"]) / 2.0 - extent["y"])),
                 card["w"], card["h"])


def cover_shape(area: Box) -> float:
    """Height over width of the card that fills ``area`` both ways."""
    angle = math.radians(COVER_TILT)
    sin, cos = math.sin(angle), math.cos(angle)
    across, down = (COVER_EDGE["left"] + COVER_EDGE["right"],
                    COVER_EDGE["top"] + COVER_EDGE["bottom"])
    width = area["w"] - across * cos - down * sin
    height = area["h"] - across * sin - down * cos
    return (height * cos - width * sin) / (width * cos - height * sin)


def cover_elements(cover: Dict) -> List[Dict]:
    """Everything drawn on the cover's ground, and the room each one takes."""
    title, slack = cover["title"]["rect"], cover["title"]["size"] * 0.12
    has_marker = any(run["accent"] for line in cover["title"]["lines"] for run in line)
    lead = slack if has_marker else 0.0
    chip = [{"name": "episode", "rect": cover["episode"]["rect"]}] if cover.get("episode") else []
    return chip + [{"name": "title", "rect": {"x": round(title["x"] - lead, 1), "y": title["y"],
                                       "w": round(title["w"] + lead, 1), "h": title["h"]}},
            {"name": "proof", "rect": {key: round(value, 1)
                                       for key, value in cover_extent(cover["card"]).items()}}]


def is_democut(name: str) -> bool:
    return name.lower().replace("-", "").replace(" ", "") == "democut"


def cut_stroke(word: str, role: str, size: float, line_height: float, tones: Dict) -> Dict:
    """Where the line that slices the logo's C crosses ``word``, in its own box."""
    face = fonts.metrics(role)
    top, _ = face.ink(word[0])
    return {"x": round(face.advance(word[0]) * size / 2.0, 1),
            "y": round(line_height / 2.0 + ((face.ascent - face.descent) / 2.0 - top / 2.0) * size, 1),
            "h": round(top * size, 1), "colour": tones["cut"]}


def name_lines(project: str) -> List[str]:
    """A project's name on one line or two, the way its owner writes it."""
    if is_democut(project):
        return ["Demo", "Cut"]
    words = [word for word in re.split(r"[-_\s./]+", project) if word] or [project]
    if len(words) == 1:
        return words
    splits = [(" ".join(words[:at]), " ".join(words[at:])) for at in range(1, len(words))]
    return list(min(splits, key=lambda pair: max(map(len, pair))))


def hook_on_first_frame(scene: Dict) -> bool:
    """Whether frame 0, which TikTok shows as the preview, carries the hook."""
    if scene["type"] in ("title", "cta"):
        return bool(scene["title"]["lines"])
    return bool(scene["headline"]) and scene["headline"]["at"] == 0


def camera_rect(placed: _Layout, rect: Rect) -> Box:
    """A source rectangle in the window's own pixels, before the pose."""
    scale = placed.layout["scale"]
    return {"x": placed.layout["offset_x"] + (rect.x - placed.crop["x"]) * scale,
            "y": placed.layout["offset_y"] + (rect.y - placed.crop["y"]) * scale,
            "w": rect.w * scale, "h": rect.h * scale}


# --------------------------------------------------------------------------
# Props
# --------------------------------------------------------------------------

def frame_at(seconds: float, fps: int) -> int:
    """The nearest frame. A moment halfway between two goes to the later one, wherever
    in the film it is: the sums that led to it are off by less than the margin."""
    return int(math.floor(seconds * fps + 0.501))


def caption_tone(scenes: Sequence[Dict], frame: int) -> str:
    """The ground a caption that appears at ``frame`` is drawn over."""
    current = scenes[0]
    for scene in scenes:
        if frame >= scene["from"] + (0 if scene["opening"] else 5):
            current = scene
    if (current["type"] == "versus"
            and frame < current["from"] + current["cutAt"] + current["cutFrames"] // 2):
        return current["before"]["tone"]
    return current["tone"]


def split_pops(pops, scenes: Sequence[Dict], fps: int, setting: TypeSetting) -> List[Dict]:
    """The caption pops as props. One that spans a cut changes ground with it."""
    found = []  # type: List[Dict]
    for pop in pops:
        start = frame_at(pop.start, fps)
        end = max(start + 1, frame_at(pop.end, fps))
        words = [{"text": setting.spoken_case(word["text"]), "from": frame_at(word["start"], fps),
                  "to": max(frame_at(word["start"], fps) + 1, frame_at(word["end"], fps))}
                 for word in pop.words]
        tones = []  # type: List[Dict]
        for frame in range(start, end):
            tone = caption_tone(scenes, frame)
            if not tones or tones[-1]["tone"] != tone:
                tones.append({"at": frame, "tone": tone})
        found.append({"scene": pop.scene, "from": start, "durationInFrames": end - start,
                      "size": pop.size, "tones": tones, "words": words})
    return found


def disclosure_size(text: str, hud: Dict, column: Dict[str, int],
                    setting: TypeSetting, number: str = "") -> int:
    """The largest type that keeps the disclosure beside the timecode, and beside the
    number of the episode when there is one."""
    room = column["w"] - 32 - (28 + 30 + 8 * setting.mono_advance * int(hud["size"])) - 14 - 28
    if number:
        room -= 14 + 28 + fonts.text_width(number, setting.plain, int(hud["size"]))
    size = int(hud["size"]) + 2
    while size > 26 and fonts.text_width(text, setting.plain, size) > room:
        size -= 1
    return size


def build(plan: EditPlan, preset: Dict, transitions: List[Dict], pops,
          staging: Staging, work: Path, library=None) -> MotionBuild:
    """Everything Remotion needs, plus everything QA will check it against."""
    builder = Builder(plan, preset, staging, work, library)
    if builder.look:
        staging.add_fonts(builder.look["faces"].values())
    motion = preset["motion"]
    fps = builder.fps
    shared = [spec["durationInFrames"] for spec in transitions]
    scenes = []
    for index, scene in enumerate(plan.scenes):
        entering = shared[index - 1] if index else 0
        leaving = shared[index] if index < len(shared) else 0
        if index:
            # The picture changes hands in the middle of the overlap.
            builder.event(scene, int(entering * 0.4), transitions[index - 1]["kind"])
        scenes.append(builder.build_scene(scene, index, entering, leaving))

    for pop in pops:
        builder.events.append({"at": round(pop.start, 4), "kind": "caption",
                               "scene": pop.scene})
        builder.record(pop.scene, "caption", pop.size, pop.text)
    hud, column = motion["hud"], builder.column()
    number = episode.mark(plan)
    label_size = (disclosure_size(plan.source_label, hud, column, builder.type, number)
                  if plan.source_label else 28)
    if plan.source_label:
        builder.record("plan", "source_label", label_size, plan.source_label)
    builder.record("plan", "timecode", int(hud["size"]), "00:00:00")
    builder.record("plan", "edge", EDGE_LABEL)
    if number:
        builder.record("plan", "episode", int(hud["size"]), number)

    total = max(2, int(round(plan.total_duration * fps)))
    for scene in scenes:
        scene["pulses"].sort(key=lambda pulse: pulse["at"])
        scene["shakes"].sort()
    props = {
        "schema": SCHEMA,
        "project": plan.project,
        "language": plan.language,
        "edge": endcard.edge(plan),
        "theme": theme_of(preset),
        "output": {"width": builder.width, "height": builder.height,
                   "fps": fps, "durationInFrames": total},
        "hud": {"y": int(hud["y"]), "size": int(hud["size"]),
                "height": int(hud["height"]), "disclosure": plan.source_label,
                "disclosureSize": label_size, "episode": number},
        "timeline": {"y": int(motion["timeline"]["y"]), "h": int(motion["timeline"]["h"]),
                     "wave": []},
        "caption": {"top": int(motion["caption"]["top"]),
                    "lineHeight": int(motion["caption"]["line_height"]),
                    "style": motion["caption"].get("style", "surligne")},
        "column": column,
        "audio": None,
        "cover": builder.cover(plan.scenes[0], scenes[0]["tone"]),
        "captions": split_pops(pops, scenes, fps, builder.type),
        "scenes": scenes,
        "transitions": transitions,
    }
    builder.events.sort(key=lambda event: event["at"])
    return MotionBuild(props, builder.geometry, legibility_report(builder, preset, scenes[0]),
                       rhythm.summary(builder.events, plan.total_duration),
                       builder.overlay_report, builder.layout, builder.warnings)


def legibility_report(builder: Builder, preset: Dict, first: Optional[Dict] = None) -> Dict:
    """The numbers QA judges readability by, measured where they were chosen."""
    frame_area = float(builder.width * builder.height)
    body = [item for item in builder.text_metrics
            if item["role"] in render_module.BODY_ROLES]
    fine = [item for item in builder.text_metrics
            if item["role"] in render_module.FINE_PRINT_ROLES]
    by_role = {}  # type: Dict[str, int]
    for item in builder.text_metrics:
        by_role[item["role"]] = min(by_role.get(item["role"], 10 ** 6), item["size_px"])

    band = builder.caption_band()
    proof, overlap = [], []
    for entry in builder.geometry:
        content = entry.get("content")
        if not content or entry["type"] not in PROOF_TYPES:
            continue
        proof.append({
            "scene": entry["scene"], "rect": content,
            "area_ratio": round(content["w"] * content["h"] / frame_area, 4),
            "height_ratio": round(content["h"] / float(builder.height), 4),
            # Rows between the bottom of the proof and the captions.
            "caption_clearance_px": int(band["top"] - content["y"] - content["h"]),
        })
        # The whole window, not just the focus: the captions have their own band.
        if content["y"] + content["h"] > band["top"]:
            overlap.append(entry["scene"])

    window = preset["motion"]["window"]
    return {
        "engine": "motion",
        "frame": [builder.width, builder.height],
        "stage": _rect(window["x"], window["y"], window["w"], window["h"]),
        "min_body_text_px": min((item["size_px"] for item in body), default=None),
        "min_fine_print_px": min((item["size_px"] for item in fine), default=None),
        "text_px_by_role": by_role,
        "hook_on_first_frame": hook_on_first_frame(first) if first else None,
        "caption_band": band,
        "safe_zones": dict(preset["motion"]["safe"]),
        "proof_scenes": proof,
        "max_proof_area_ratio": max((item["area_ratio"] for item in proof), default=0.0),
        "proof_over_caption_band": overlap,
        "proof_height_ratio": max((item["height_ratio"] for item in proof), default=0.0),
    }
