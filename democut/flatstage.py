"""Where the FFmpeg engine puts a look's type, stickers and captions.

``flatart`` knows how a look draws, this module what is drawn and where. The
ground of a scene, with its titles, is printed once into a PNG; captions,
stickers and counters are printed over the assembled film. What must keep its
distance is recorded the way the motion engine records it, so QA measures both
engines with the same rule (see ``clearance``).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from democut import captions, clearance, endcard, episode, ffmpeg, flatart, fontmetrics, overlays
from democut import stage as motion_stage
from democut.flatart import capitals, grown, shape_of
from democut.sheet import Sheet, text_width

SIDE, WIDE = 64, 952
TITLE_TOP, TITLE_BOTTOM = 300, 1300
HEADLINE_SIZES = (96, 46)
TITLE_FLOOR = 48
STICKER_FLOOR = 44
STICKER_GRID = (13, 37)
ANGLES = {"tape": (-3.0, 2.5), "stamp": (-6.0, 5.0, -4.0, 7.0), "burst": (-6.0, 5.0, -4.0, 7.0)}
POP = ((0, 2, 0.7), (2, 4, 1.1))        # frames, and how large a sticker is until it settles
# Room given to a sticker under a proof that has none to spare, tried in order.
SPARE = (0, 130, 190, 250)
# How far each look draws around a card: left, top, right, bottom.
CARD_EDGE = {"riso-zine": (6, 6, 28, 28), "neon-arcade": (12, 12, 12, 12),
             "clay-pop": (22, 22, 22, 22), "editorial-luxe": (3, 3, 3, 3),
             "blueprint": (6, 50, 6, 6), "scrapbook": (30, 56, 30, 24),
             "breaking-news": (10, 34, 10, 34), "manga": (18, 18, 28, 28),
             "cinema-noir": (12, 12, 12, 12), "swiss-brutal": (6, 6, 6, 6)}


def _rect(x: float, y: float, w: float, h: float) -> Dict[str, float]:
    return {"x": float(x), "y": float(y), "w": float(w), "h": float(h)}


class Title(object):
    """Lines of type that have been measured, and the box their ink fills."""

    def __init__(self, lines, size: int, top: float, pitch: float):
        self.lines, self.size, self.top, self.pitch = lines, size, top, pitch
        self.rect = {}  # type: Dict[str, float]


class FlatStage(object):
    SPARE = SPARE

    def __init__(self, preset: Dict, plan, work: Path, metrics: List[Dict]):
        self.preset, self.plan, self.work = preset, plan, Path(work)
        self.look = preset["look"]
        self.art = flatart.of(self.look)
        self.type = motion_stage.TypeSetting(preset)
        self.fps = int(preset["output"]["fps"])
        self.metrics = metrics
        self.grounds = {}       # type: Dict[str, Tuple[Sheet, str]]
        self.shapes = {}        # type: Dict[str, List[Dict]]
        self.stuck = {}         # type: Dict[str, List[Dict]]
        self.drawn = {}         # type: Dict[str, List[Dict]]
        self.warnings = []      # type: List[str]
        self._turns = 0

    # -- records -----------------------------------------------------------

    def record(self, scene_id: str, role: str, size: float, text: str) -> None:
        self.metrics.append({"scene": scene_id, "role": role, "size_px": int(size),
                             "characters": len(text)})

    def _keep(self, scene, what: str, corners, text: str = "", start: float = 0.0,
              stop: Optional[float] = None, **more) -> None:
        stop = scene.duration if stop is None else stop
        self.shapes.setdefault(scene.id, []).append(dict(
            {"what": what, "text": text, "from": int(round(start * self.fps)),
             "until": int(round(stop * self.fps)), "corners": corners}, **more))

    def forget(self, scene) -> None:
        """Start a scene again: it is laid out with more room for its sticker."""
        self.shapes.pop(scene.id, None)
        self.metrics[:] = [item for item in self.metrics if item["scene"] != scene.id]

    def layout(self) -> Dict:
        return {"min_gap": clearance.MIN_GAP, "row_gap": clearance.ROW_GAP,
                "scenes": [{"scene": scene.id, "shapes": self.shapes.get(scene.id, [])}
                           for scene in self.plan.scenes]}

    def add_rows(self, scene, rows: Sequence[Tuple[Dict, float, str]]) -> None:
        """The lines of proof a sticker may not touch: box, moment, words."""
        for rect, start, text in rows:
            self._keep(scene, "row", clearance.quad(rect), text, start)

    # -- type --------------------------------------------------------------

    def _tone(self, scene) -> Dict:
        flat = self.look["flat"]
        name = {"cta": flat["end"], "title": flat["title"]}.get(scene.type, "ink")
        return self.look["tones"][name]

    def _set(self, scene, text: str, field: str, sizes: Tuple[int, int], room: float,
             max_lines: int) -> Title:
        """The largest type that says ``text`` in ``room`` pixels of height."""
        runs = [(self.type.cased(word), role) for word, role in
                motion_stage.runs_of(text, (scene.accent or {}).get(field, ""))]
        leading = max(0.98, self.look["leading"])
        size, floor = sizes
        while True:
            lines, size = fontmetrics.fit_runs(runs, WIDE, size, floor, max_lines,
                                               self.type.tracking, None, self.type.faces)
            if size <= floor or len(lines) * size * leading <= room:
                return Title(lines, size, 0.0, size * leading)
            size -= 2

    def _line_width(self, line, size: float) -> float:
        return fontmetrics.runs_width(line, size, self.type.tracking, None, self.type.faces)

    def _place(self, title: Title, top: float) -> None:
        title.top = top
        left = self.look["flat"]["align"] == "left"
        found = []
        for index, line in enumerate(title.lines):
            wide = self._line_width(line, title.size)
            x = SIDE if left else (flatart.W - wide) / 2.0
            base = self._base(title, index)
            for word, role in line:
                up, down = fontmetrics.metrics(self.type.faces.get(role, role)).ink(word)
                found.append((x, base - up * title.size, x + wide, base + down * title.size))
        title.rect = _rect(min(box[0] for box in found), min(box[1] for box in found), 0, 0)
        title.rect["w"] = max(box[2] for box in found) - title.rect["x"]
        title.rect["h"] = max(box[3] for box in found) - title.rect["y"]

    def _base(self, title: Title, index: int) -> float:
        return (title.top + (index + 0.5) * title.pitch
                + title.size * capitals(self.type.faces["display"]) / 2.0)

    def _print(self, sheet: Sheet, title: Title, tone: Dict) -> None:
        """A title, with the word the plan marked on the look's block or in its colour."""
        left, size, tracking = self.look["flat"]["align"] == "left", title.size, self.type.tracking
        shadow = self.look["flat"].get("title_shadow")
        display = self.type.faces["display"]
        gap = fontmetrics.text_width(" ", display, size, tracking)
        words = []
        for index, line in enumerate(title.lines):
            x = SIDE if left else (flatart.W - self._line_width(line, size)) / 2.0
            for word, role in line:
                face = self.type.faces.get(role, role)
                wide = fontmetrics.text_width(word, face, size, tracking)
                words.append((x, self._base(title, index), word, role, face, wide))
                x += wide + gap
        if shadow and shadow["colour"] != tone["ground"] and size >= 80:
            for x, base, word, _, face, _ in words:
                sheet.text(x + shadow["offset"], base + shadow["offset"], word, face, size,
                           shadow["colour"], tracking=tracking)
        for x, base, word, role, face, wide in words:
            colour = tone["ink"]
            if role == "accent" and tone["word"] != tone["ink"]:
                colour = tone["word"]
            elif role == "accent" and self.art.marks:
                cap = size * capitals(face)
                box = _rect(x - size * 0.07, base - cap - size * 0.16, wide + size * 0.14,
                            cap + size * 0.32)
                self.art.mark(sheet, box, tone["highlight"]["ground"])
                colour = tone["highlight"]["ink"]
            elif role == "accent":
                sheet.box(x, base + size * 0.12, wide, max(4, size * 0.05), tone["mark"])
            sheet.text(x, base, word, face, size, colour, tracking=tracking)

    # -- the ground of a scene ---------------------------------------------

    def ground(self, scene, cards: Sequence[Dict] = (), logo: Optional[Dict] = None,
               captioned: Optional[Tuple[str, float]] = None) -> str:
        """Lay a scene out on its art. Returns the name of the PNG it becomes."""
        tone, poster = self._tone(scene), scene.type in ("title", "cta")
        sheet = Sheet(fps=self.fps)
        order = [entry.id for entry in self.plan.scenes].index(scene.id)
        page = flatart.Page({"title": "title", "cta": "end"}.get(scene.type, "proof"),
                            tone["ground"], order + 1, len(self.plan.scenes),
                            getattr(self.plan, "project", "") or "DemoCut",
                            cards[0] if cards else None)
        title = command = subtitle = None
        if poster:
            title, command, subtitle = self._poster(scene, logo)
            page.title = title.rect
            page.words = [title.rect] + ([command] if command else [])
        self.art.page(sheet, page)
        self.drawn[scene.id] = page.drawn
        for card in cards:
            self.art.hold(sheet, card)
        if scene.headline.strip() and not poster:
            title = self._headline(scene, cards)
        if title:
            role = "title" if poster else "headline"
            if not poster:
                self.art.heading(sheet, title.rect)
            under = self.art.poster_tone if poster else None
            self._print(sheet, title, self.look["tones"][under] if under else tone)
            self.record(scene.id, role, title.size, scene.title if poster else scene.headline)
            self._keep(scene, "title", clearance.quad(title.rect),
                       scene.title if poster else scene.headline)
        if scene.headline.strip() and cards and not poster:
            edge = CARD_EDGE[self.look["slug"]]
            self._keep(scene, "card", clearance.quad(cards[0], edge))
        if subtitle:
            for index, line in enumerate(subtitle["lines"]):
                self._centre(sheet, line, "text", subtitle["size"],
                             subtitle["top"] + index * subtitle["size"] * 1.25, tone["ink"])
                self.record(scene.id, "subtitle", subtitle["size"], line)
        if command:
            self._command(sheet, scene, command, tone)
        if scene.type == "cta":
            self._signature(sheet, scene, tone)
        self._small(sheet, scene, tone)
        if captioned:
            self._legend(sheet, scene, *captioned)
        self.grounds[scene.id] = (sheet, tone["ground"])
        return "ground-%s.png" % scene.id

    def _face(self, name: str) -> str:
        return self.look["faces"].get(name, self.look["faces"]["label"])

    def _centre(self, sheet: Sheet, line: str, name: str, size: float, top: float,
                colour: str) -> None:
        face = self._face(name)
        wide = text_width(line, face, size)
        x = SIDE if self.look["flat"]["align"] == "left" else (flatart.W - wide) / 2.0
        sheet.text(x, top + size * (0.5 + capitals(face) / 2.0), line, face, size, colour)

    def _headline(self, scene, cards: Sequence[Dict]) -> Title:
        top = 190 if scene.label.strip() or episode.mark(self.plan) else 132
        edge = CARD_EDGE[self.look["slug"]][1]
        bottom = (cards[0]["y"] if cards else 350) - edge - clearance.MIN_GAP - 4
        title = self._set(scene, scene.headline, "headline", HEADLINE_SIZES, bottom - top, 2)
        self._place(title, 0)
        # What counts is the ink: a line box is taller, and an accent rises out of it.
        self._place(title, max(top - title.rect["y"],
                               (top + bottom - title.rect["h"]) / 2.0 - title.rect["y"]))
        over = title.rect["y"] + title.rect["h"] - bottom
        if over > 0:
            self._place(title, title.top - over)
        return title

    def _poster(self, scene, logo: Optional[Dict]):
        """The title of a statement or an end card, with what goes under it."""
        top, bottom = TITLE_TOP, TITLE_BOTTOM
        if scene.type == "cta" and endcard.of(self.plan)["signature"] == "brand":
            top = (logo["y"] + logo["h"] if logo else 390) + 50
        text, command, subtitle, under = scene.subtitle.strip(), None, None, 0.0
        if text and scene.type == "cta":
            mono, size = self.look["faces"]["mono_bold"], 46
            advance = fontmetrics.text_width("0", mono, size)
            rows = captions.wrap(text, max(8, int((WIDE - 60) / advance)), max_lines=3)
            command = {"rows": rows, "size": size, "w": max(map(len, rows)) * advance + 60,
                       "h": len(rows) * 62 + 40}
            under = command["h"] + self.art.gap
        elif text:
            face, size = self._face("text"), 52
            average = text_width(text, face, size) / len(text)
            subtitle = {"lines": captions.wrap(text, max(8, int(WIDE / average)), max_lines=3),
                        "size": size}
            under = len(subtitle["lines"]) * size * 1.25 + 44
        room = min(660.0, bottom - top - under)
        style = self.preset["motion"]["title"]
        title = self._set(scene, scene.title, "title", (int(style["size"]), TITLE_FLOOR), room,
                          int(style["max_lines"]))
        whole = len(title.lines) * title.pitch
        self._place(title, max(top, (top + bottom - whole - under) / 2.0))
        low = max(title.top + whole, title.rect["y"] + title.rect["h"])
        if command:
            command["y"] = low + self.art.gap
            command["x"] = SIDE if self.look["flat"]["align"] == "left" else (
                flatart.W - command["w"]) / 2.0
        if subtitle:
            subtitle["top"] = low + 44
        return title, command, subtitle

    def _command(self, sheet: Sheet, scene, command: Dict, tone: Dict) -> None:
        """The one command to remember, in the look's mono, on the look's plate."""
        plate, mono = tone["highlight"], self.look["faces"]["mono_bold"]
        left, box = command["x"], _rect(*[command[side] for side in "xywh"])
        sheet.shape(shape_of(grown(box, 5)), tone["ink"])
        sheet.shape(shape_of(box), plate["ground"])
        for index, row in enumerate(command["rows"]):
            line = box["y"] + 20 + 62 * (index + 0.5) + command["size"] * capitals(mono) / 2.0
            sheet.text(left + 30, line, row, mono, command["size"], plate["ink"])
            self.record(scene.id, "subtitle", command["size"], row)
        self._keep(scene, "command", clearance.quad(grown(box, 5)), scene.subtitle)

    def _signature(self, sheet: Sheet, scene, tone: Dict) -> None:
        card = endcard.of(self.plan)
        if card["signature"] != "brand":
            return
        if endcard.link(self.plan):
            self._centre(sheet, endcard.link(self.plan), "label", 48, 1340, tone["ink"])
            self.record(scene.id, "link", 48, endcard.link(self.plan))
        if not card["logo"]:
            face = self._face("label")
            size = min(72, int(72 * WIDE / max(1.0, text_width(card["name"], face, 72))))
            self._centre(sheet, card["name"], "label", size, 300, tone["ink"])
            self.record(scene.id, "mark", size, card["name"])

    def _small(self, sheet: Sheet, scene, tone: Dict) -> None:
        """The name of the beat, the number of the episode and where the pictures come from."""
        layout, plate = self.preset["layout"], tone["highlight"]
        size, y = int(layout["label_size"]) + 4, 130
        face, number = self._face("label"), episode.mark(self.plan)
        for text, role, right in ((scene.label.strip().upper(), "label", False),
                                  (number, "episode", True)):
            if not text:
                continue
            wide = text_width(text, face, size) + 32
            box = _rect(flatart.W - SIDE - wide if right else SIDE, y, wide, size + 14)
            sheet.shape(shape_of(box), plate["ground"])
            sheet.text(box["x"] + 16, y + box["h"] / 2.0 + size * capitals(face) / 2.0, text, face,
                       size, plate["ink"])
            self.record(scene.id, role, size, text)
        text = self.plan.source_label.strip()
        if text:
            size, colours = int(layout["badge_size"]), self.preset["colours"]
            wide = text_width(text, "sans_bold", size) + 44
            box = _rect((flatart.W - wide) / 2.0, int(layout["badge_y"]) - 12, wide, size + 26)
            sheet.shape(shape_of(box), colours["surface"])
            sheet.text(box["x"] + 22, box["y"] + box["h"] / 2.0 + size * capitals("sans_bold") / 2.0,
                       text, "sans_bold", size, colours["text"])
            self.record(scene.id, "source_label", size, text)

    def _legend(self, sheet: Sheet, scene, text: str, top: float) -> None:
        """What a picture is, on a strip under it."""
        size, colours = 40, self.preset["colours"]
        wide = min(WIDE, text_width(text, "sans_bold", size) + 40)
        box = _rect((flatart.W - wide) / 2.0, top, wide, size + 18)
        sheet.shape(shape_of(box), colours["surface"])
        sheet.text(box["x"] + 20, box["y"] + box["h"] / 2.0 + size * capitals("sans_bold") / 2.0,
                   text, "sans_bold", size, colours["text"])
        self.record(scene.id, "caption", size, text)

    def key(self, scene_id: str) -> List:
        sheet, ground = self.grounds[scene_id]
        return [ground, self.art.grain, sheet.steps]

    def print_ground(self, scene_id: str, fonts: str) -> None:
        sheet, ground = self.grounds[scene_id]
        filters, inputs, last = sheet.graph(self.work, "ground-" + scene_id, "[0:v]", 1, 1, fonts)
        # The same grain in every channel, and the same one each time.
        filters.append("%s%sformat=rgb24[png]" % (
            last, "format=yuv444p,noise=c0_seed=7:c0_strength=%d," % self.art.grain
            if self.art.grain else ""))
        source = "color=c=0x%s:s=%dx%d:r=%d:d=1,format=gbrp" % (
            ground.lstrip("#"), flatart.W, flatart.H, self.fps)
        ffmpeg.ffmpeg(["-f", "lavfi", "-i", source] + inputs + [
            "-filter_complex", ";".join(filters), "-map", "[png]", "-frames:v", "1",
            "-update", "1", "ground-%s.png" % scene_id], cwd=self.work)

    # -- stickers and counters ---------------------------------------------

    def _wanted(self, scene) -> List:
        """The stickers and counters of a scene, as many as the look allows, and when."""
        chosen = [item for item in scene.overlays if item.kind in ("sticker", "counter")]
        limit = int(self.preset["motion"]["stickers"])
        stickers = [item for item in chosen if item.kind == "sticker"][:limit]
        chosen = [item for item in chosen if item.kind == "counter" or item in stickers]
        found = []
        for index, item in enumerate(chosen):
            at = item.at
            if at is None:
                at = 0.5 + (scene.duration - 1.0) * index / float(max(1, len(chosen)))
            end = min(scene.duration - 0.1,
                      at + (item.hold or overlays.DEFAULT_HOLD[item.kind]))
            if end - at >= 10.0 / self.fps:
                found.append((item, at, end))
        return found

    def _shaped(self, item, scale: float) -> Dict:
        """A sticker at a share of its full size: its lines, their sizes, its box."""
        tracking, face = self.look["tracking"], self.look["faces"]["label"]

        def width(text: str, size: float) -> float:
            return text_width(text, face, size, tracking)
        if item.kind == "counter":
            data = item.data
            figure = "%s%s%s" % (data["prefix"], overlays.format_number(data["value"]),
                                 data["suffix"])
            size = round(300 * scale)
            lines = [(figure, size)]
            if data["label"]:
                label = self.type.cased(data["label"])
                lines.append((label, max(STICKER_FLOOR, round(size * 0.24))))
            w = max(width(*line) for line in lines)
            return {"lines": lines, "shape": "stamp", "size": lines[-1][1],
                    "box": (w + 0.3 * size, sum(line[1] for line in lines) * 0.98 + 0.16 * size)}
        shape, text = item.data["shape"], self.type.cased(item.data["text"])
        lines = [text] if shape == "tape" else motion_stage.sticker_lines(
            text, 7 if shape == "burst" else 11)
        size = max(STICKER_FLOOR, round({"stamp": 108, "tape": 60, "burst": 84}[shape] * scale))
        widest = max(width(line, size) for line in lines)
        high = len(lines) * size * 0.98
        if shape == "burst":
            box = (math.hypot(widest, high) / 0.85 * 1.05,) * 2
        elif shape == "tape":
            box = (widest + 28 + 0.7 * size, high + 0.34 * size)
        else:
            box = (widest + 0.68 * size, high + 0.44 * size)
        return {"lines": [(line, size) for line in lines], "shape": shape, "size": size,
                "box": box}

    def _angle(self, shape: str) -> float:
        drawn = self.look["reach"]["sticker"]
        angles = ANGLES[shape]
        return clearance.turned(self.look["reach"], self.look["knobs"],
                                angles[self._turns % len(angles)]) if drawn["turn"] else 0.0

    def stick(self, scene, area: Dict, blocked: Sequence[Tuple[Dict, float, float]],
              masks: Sequence[Dict] = (), last: bool = True) -> bool:
        """Find every sticker of a scene a free place in ``area``.

        ``blocked`` are boxes, their weight, and the second they appear at.
        False when one had no room and this was not the ``last`` try; on the
        last one it is left out and the report says so.
        """
        turns, placed, lost = self._turns, [], []
        edge = self.look["reach"]["sticker"]["edge"] + 2
        for item, at, end in self._wanted(scene):
            choice = None
            shape = "stamp" if item.kind == "counter" else item.data["shape"]
            angle = 0.0 if item.kind == "counter" else self._angle(shape)
            busy = [(rect, weight) for rect, weight, start in blocked if start < end]
            busy += [(clearance.bounds(other["corners"]), 20) for other in placed
                     if other["at"] < end and at < other["end"]]
            for step in range(100, 27, -6):
                drawn = self._shaped(item, step / 100.0)
                w, h = drawn["box"]
                around = clearance.bounds(clearance.quad(_rect(0, 0, w, h), [edge] * 4, angle))
                size = around["w"] + 2 * clearance.ROW_GAP, around["h"] + 2 * clearance.ROW_GAP
                if size[0] > min(area["w"], 760) or size[1] > area["h"]:
                    continue
                if item.slot == overlays.MASK_SLOT and masks:
                    rect, cost = overlays.stuck_on(masks[0], size, area), 0.0
                else:
                    slot = item.slot if item.slot != overlays.MASK_SLOT else None
                    rect, cost = overlays.place(size, area, busy, slot, STICKER_GRID)
                hard = any(weight >= 10 and overlays.overlap(rect, box) for box, weight in busy)
                if cost <= 0 or (item.slot and not hard):
                    centre = rect["x"] + size[0] / 2.0, rect["y"] + size[1] / 2.0
                    box = _rect(centre[0] - w / 2.0, centre[1] - h / 2.0, w, h)
                    choice = dict(drawn, box=box, angle=angle, at=at, end=end, item=item,
                                  corners=clearance.quad(box, [edge - 2] * 4, angle))
                    break
            if choice:
                placed.append(choice)
                self._turns += 1
            else:
                lost.append(item)
        if lost and not last:
            self._turns = turns
            return False
        for item in lost:
            self.warnings.append("scene %s: no free place for %r, left out"
                                 % (scene.id, item.text()))
        for choice in placed:
            text = choice["item"].text()
            self.record(scene.id, "counter" if choice["item"].kind == "counter" else "sticker",
                        choice["size"], text)
            self._keep(scene, "sticker", choice["corners"], text, choice["at"], choice["end"],
                       **({"placed": True} if choice["item"].slot else {}))
        self.stuck[scene.id] = placed
        return True

    def blocks(self, scene, *whats: str) -> List[Tuple[Dict, float, float]]:
        """What has been recorded of a scene, with the air a sticker leaves around it."""
        air = {"title": clearance.MIN_GAP - clearance.ROW_GAP + 2}
        return [(grown(clearance.bounds(shape["corners"]), air.get(shape["what"], 4)), 20.0,
                 shape["from"] / float(self.fps))
                for shape in self.shapes.get(scene.id, []) if shape["what"] in whats] + [
                    (rect, 3.0, 0.0) for rect in self.drawn.get(scene.id, []) if "art" in whats]

    def _draw_sticker(self, sheet: Sheet, choice: Dict) -> None:
        x, y = flatart.middle(choice["box"])
        with sheet.turned(choice["angle"], x, y):
            colour = self.art.sticker(sheet, choice["box"], choice["shape"])
            self.art.letter(sheet, choice["box"], choice["lines"], colour)

    # -- over the film -----------------------------------------------------

    def over(self, track, lead_in: float) -> Sheet:
        """Captions, stickers and counters, on the clock of the whole film."""
        sheet, style = Sheet(fps=self.fps), self.preset["motion"]["caption"]
        for scene in self.plan.scenes:
            start = int(round(scene.start_time * self.fps))
            for choice in self.stuck.get(scene.id, []):
                first = start + int(round(choice["at"] * self.fps))
                final = start + int(round(choice["end"] * self.fps))
                x, y = flatart.middle(choice["box"])
                for since, until, scale in POP:
                    with sheet.during(first + since, first + until), sheet.scaled(
                            scale, None, x, y):
                        self._draw_sticker(sheet, choice)
                with sheet.during(first + POP[-1][1], final):
                    self._draw_sticker(sheet, choice)
        pops = captions.build_pops(self.plan, track, lead_in, int(style["size"]),
                                   int(style["min_size"]), WIDE - 80, self.type.caption_width)
        for index, pop in enumerate(pops):
            flatart.caption(sheet, self.art, self.type, pop, index, self.fps,
                            self.look["flat"]["align"])
            self.record(pop.scene, "caption", pop.size,
                        " ".join(word["text"] for word in pop.words))
        return sheet
