"""The edit plan: schema, validation, and timeline resolution.

An ``edit-plan.json`` is the contract between editorial judgement (the Claude
skills, or a human) and the renderer. The renderer accepts nothing else, so
every rule that protects the output lives here and is checked before a single
frame is encoded.
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from democut import endcard
from democut import episode as episode_module
from democut import lengths
from democut import overlays as overlays_module
from democut import platforms
from democut import post as post_module
from democut import presets
from democut import style as style_module
from democut import text as text_module
from democut.voice import ENGINES as VOICE_ENGINES

SCENE_TYPES = ("title", "capture", "terminal", "artifact", "split", "cta")

# Scene types that show something the viewer can check for themselves.
PROOF_TYPES = ("capture", "terminal", "artifact", "split")

DEFAULT_MIN_DURATION = {
    "title": 1.2,
    "capture": 2.0,
    "terminal": 2.0,
    "artifact": 1.8,
    "split": 1.4,
    "cta": 1.5,
}

# A headline is the one short line a proof scene may carry. Longer than this
# and it stops being a hook and starts competing with the captions.
MAX_HEADLINE_CHARS = 42

# The longest video lasts 75 s: one scene asking for more is a slip, and would keep
# the voice or the renderer busy for hours.
MAX_VOICE_CHARS = 1500
MAX_SCENE_SECONDS = 120.0

# Silence held after a spoken line, unless the scene overrides it.
DEFAULT_TAIL = 0.38

# The silence a viewer hears between two scenes. Voices are laid end to end,
# this far apart, whatever the pictures do: a line may start a little before its
# scene (an editor's J-cut) rather than leave a hole over a held picture.
VOICE_GAP = 0.03
MAX_VOICE_LEAD = 0.35

# Editorial gates from BRIEF.md P0.2.
MAX_HOOK_END = 2.0
MAX_PROOF_START = 5.0

# ``*word*`` in a title: the one word set in the accent face.
_ACCENT_RE = re.compile(r"\*([^*\s][^*]*)\*")

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_TIMECODE_RE = re.compile(
    r"^(?:(?:(\d+):)?([0-5]?\d):)?([0-5]?\d(?:[.,]\d{1,3})?)$"
)
# Evidence strings that count as pointing at something checkable.
_SOURCE_HINT_RE = re.compile(r"(\d+:\d\d|#L\d+|\.(md|py|json|txt|log|sh|mov|mp4|png)\b|/)")


class PlanError(ValueError):
    """The plan is not renderable. Carries every problem found, not just one."""

    def __init__(self, problems: Sequence[str]):
        self.problems = list(problems)
        super().__init__("invalid edit plan:\n  - " + "\n  - ".join(self.problems))


def parse_timecode(value: Any, field: str = "timecode") -> float:
    """Parse ``HH:MM:SS.mmm`` / ``MM:SS.mmm`` / ``SS.mmm`` / a number of seconds."""
    if isinstance(value, bool):
        raise PlanError(["%s: expected a timecode, got a boolean" % field])
    if isinstance(value, (int, float)):
        seconds = float(value)
        if not math.isfinite(seconds) or seconds < 0:
            raise PlanError(["%s: expected finite nonnegative time (%s)" % (field, value)])
        return seconds
    if not isinstance(value, str):
        raise PlanError(["%s: expected a timecode string, got %r" % (field, value)])
    text = value.strip()
    match = _TIMECODE_RE.match(text)
    if not match:
        raise PlanError(
            ["%s: %r is not a valid timecode (use HH:MM:SS.mmm)" % (field, value)]
        )
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2) or 0)
    seconds = float(match.group(3).replace(",", "."))
    return hours * 3600 + minutes * 60 + seconds


def format_timecode(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    rest = seconds - hours * 3600 - minutes * 60
    return "%02d:%02d:%06.3f" % (hours, minutes, rest)


def same_word(word: str, accent: str) -> bool:
    """``montage`` and ``montage.`` are the same word of a title."""
    marks = " .,;:!?\u2026\u00a0"
    return bool(accent) and word.strip(marks) == accent.strip(marks)


class Rect(object):
    """An axis-aligned rectangle in *source* pixel coordinates."""

    def __init__(self, x: int, y: int, w: int, h: int):
        self.x, self.y, self.w, self.h = x, y, w, h

    @classmethod
    def from_json(cls, raw: Any, field: str, problems: List[str]) -> Optional["Rect"]:
        if not isinstance(raw, dict):
            problems.append("%s: expected an object with x, y, w, h" % field)
            return None
        values = {}
        for key in ("x", "y", "w", "h"):
            value = raw.get(key)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                problems.append("%s.%s: expected a number" % (field, key))
                return None
            if not math.isfinite(value):
                problems.append("%s.%s: expected a finite number" % (field, key))
                return None
            values[key] = int(round(value))
        if values["w"] <= 0 or values["h"] <= 0:
            problems.append("%s: width and height must be positive" % field)
            return None
        if values["x"] < 0 or values["y"] < 0:
            problems.append("%s: x and y must not be negative" % field)
            return None
        return cls(values["x"], values["y"], values["w"], values["h"])

    def to_dict(self) -> Dict[str, int]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return "Rect(%d, %d, %d, %d)" % (self.x, self.y, self.w, self.h)


class Click(object):
    """A pointer click to replay over a capture, in *source* pixel coordinates.

    Purely presentational: the motion engine draws a cursor travelling to the
    point and a ripple at it. It never changes what the capture shows.
    """

    def __init__(self, at: float, x: int, y: int):
        self.at, self.x, self.y = at, x, y

    @classmethod
    def from_json(cls, raw: Any, field: str, problems: List[str]) -> Optional["Click"]:
        if not isinstance(raw, dict):
            problems.append("%s: expected an object with at, x, y" % field)
            return None
        try:
            at = parse_timecode(raw.get("at", 0), "%s.at" % field)
        except PlanError as exc:
            problems.extend(exc.problems)
            return None
        values = {}
        for key in ("x", "y"):
            value = raw.get(key)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                problems.append("%s.%s: expected a number" % (field, key))
                return None
            if not math.isfinite(value) or value < 0:
                problems.append("%s.%s: expected a finite nonnegative number"
                                % (field, key))
                return None
            values[key] = int(round(value))
        return cls(at, values["x"], values["y"])

    def to_dict(self) -> Dict[str, Any]:
        return {"at": round(self.at, 3), "x": self.x, "y": self.y}


class TerminalLine(object):
    def __init__(self, text: str, at: Optional[float], kind: str):
        self.text = text
        self.at = at
        self.kind = kind  # "command" | "output" | "result"


class Panel(object):
    """One half of a ``split`` scene: a still taken from a rush or an image.

    ``fit`` is the whole point of the type. ``contain`` shows the frame as the
    recorder handed it over -- letterboxed in a vertical frame, which is the
    "before". ``fill`` shows the same material framed the way DemoCut would,
    which is the "after".
    """

    def __init__(self, source: str, at: float, label: str, fit: str,
                 focus: Optional["Rect"], masks: Sequence["Rect"] = ()):
        self.source = source
        self.at = at
        self.label = label
        self.fit = fit  # "contain" | "fill"
        self.focus = focus
        self.masks = list(masks)

    def to_dict(self) -> Dict[str, Any]:
        data = {"source": self.source, "at": format_timecode(self.at),
                "label": self.label, "fit": self.fit}
        if self.focus:
            data["focus"] = self.focus.to_dict()
        if self.masks:
            data["masks"] = [mask.to_dict() for mask in self.masks]
        return data


class Scene(object):
    """One typed scene. Durations are filled in by :func:`resolve_timeline`."""

    def __init__(self, index: int, raw: Dict[str, Any], problems: List[str], base_dir: str):
        self.index = index
        self.raw = raw
        field = "scenes[%d]" % index

        self.id = raw.get("id")
        if not isinstance(self.id, str) or not _SLUG_RE.match(self.id):
            problems.append(
                "%s.id: expected a short lowercase slug, got %r" % (field, self.id)
            )
            self.id = self.id if isinstance(self.id, str) else "scene%d" % index

        self.type = raw.get("type")
        if self.type not in SCENE_TYPES:
            problems.append(
                "%s.type: %r is not one of %s" % (field, self.type, ", ".join(SCENE_TYPES))
            )

        self.voice = raw.get("voice") or ""
        if not isinstance(self.voice, str):
            problems.append("%s.voice: expected a string" % field)
            self.voice = ""
        self.voice = self.voice.strip()

        self.label = raw.get("label") or ""
        self.title = raw.get("title") or ""
        self.subtitle = raw.get("subtitle") or ""
        # The short line a proof scene may carry above the stage. Title scenes
        # already have `title`; asking for both would be two hooks at once.
        self.headline = raw.get("headline") or ""
        for name in ("label", "title", "subtitle", "headline"):
            if not isinstance(getattr(self, name), str):
                problems.append("%s.%s: expected a string" % (field, name))
                setattr(self, name, "")
        # One word per title may be set in the accent serif, marked ``*so*``.
        self.accent = {}  # type: Dict[str, str]
        for name in ("title", "headline"):
            setattr(self, name, self._take_accent(raw, name, field, problems))
        if self.headline and self.type in ("title", "cta"):
            problems.append(
                "%s.headline: a %s scene already has a title -- use that"
                % (field, self.type)
            )
        if len(self.headline) > MAX_HEADLINE_CHARS:
            problems.append(
                "%s.headline: %d characters, keep it under %d so it stays one "
                "readable line" % (field, len(self.headline), MAX_HEADLINE_CHARS)
            )

        if len(self.voice) > MAX_VOICE_CHARS:
            problems.append("%s.voice: %d characters, the limit is %d: split it into scenes"
                            % (field, len(self.voice), MAX_VOICE_CHARS))

        self.evidence = raw.get("evidence")
        if not isinstance(self.evidence, str) or not self.evidence.strip():
            problems.append(
                "%s.evidence: required -- name the timecode or file that backs "
                "this scene (use \"framing, no factual claim\" when it states "
                "nothing checkable)" % field
            )
            self.evidence = ""
        self.evidence = self.evidence.strip()

        self.min_duration = raw.get("min_duration")
        if self.min_duration is None:
            self.min_duration = DEFAULT_MIN_DURATION.get(self.type, 1.5)
        elif not isinstance(self.min_duration, (int, float)) or isinstance(
            self.min_duration, bool
        ):
            problems.append("%s.min_duration: expected a number" % field)
            self.min_duration = DEFAULT_MIN_DURATION.get(self.type, 1.5)
        self.min_duration = float(self.min_duration)
        if not 0 <= self.min_duration <= MAX_SCENE_SECONDS:
            problems.append("%s.min_duration: expected 0 to %g seconds" % (field, MAX_SCENE_SECONDS))
            self.min_duration = DEFAULT_MIN_DURATION.get(self.type, 1.5)

        # Silence held after the spoken line. Short on a hook, where every
        # tenth of a second counts against the 2 s gate; roomier elsewhere.
        self.tail = raw.get("tail", DEFAULT_TAIL)
        if not isinstance(self.tail, (int, float)) or isinstance(self.tail, bool):
            problems.append("%s.tail: expected a number of seconds" % field)
            self.tail = DEFAULT_TAIL
        elif not 0.0 <= self.tail <= 2.0:
            problems.append("%s.tail: expected 0 to 2 seconds" % field)
            self.tail = DEFAULT_TAIL
        self.tail = float(self.tail)

        self.max_duration = raw.get("max_duration")
        if self.max_duration is not None:
            if not isinstance(self.max_duration, (int, float)) or isinstance(
                self.max_duration, bool
            ):
                problems.append("%s.max_duration: expected a number" % field)
                self.max_duration = None
            else:
                self.max_duration = float(self.max_duration)
                if not 0 < self.max_duration <= MAX_SCENE_SECONDS:
                    problems.append("%s.max_duration: expected up to %g seconds, more than 0"
                                    % (field, MAX_SCENE_SECONDS))
                    self.max_duration = None

        # How far the slow push-in travels over the scene, as a fraction of
        # the frame. None means "use the preset's default"; 0 disables it.
        self.push_in = raw.get("push_in")
        if self.push_in is not None:
            if not isinstance(self.push_in, (int, float)) or isinstance(self.push_in, bool):
                problems.append("%s.push_in: expected a number" % field)
                self.push_in = None
            elif not 0.0 <= self.push_in <= 0.3:
                problems.append("%s.push_in: expected 0 to 0.3" % field)
                self.push_in = None
            else:
                self.push_in = float(self.push_in)

        # Stickers, emoji, web images, logos and counters (docs/IDENTITY.md).
        self.overlays = overlays_module.parse(raw, field, problems)

        # -- type specific ------------------------------------------------
        self.source = None  # type: Optional[str]
        self.start = 0.0
        self.end = 0.0
        self.fit = "contain"
        self.zoom = None  # type: Optional[Rect]
        self.focus = None  # type: Optional[Rect]
        self.masks = []  # type: List[Rect]
        self.lines = []  # type: List[TerminalLine]
        self.panels = []  # type: List[Panel]
        self.clicks = []  # type: List[Click]
        self.caption = ""

        if self.type == "capture":
            self._parse_capture(raw, field, problems, base_dir)
        elif self.type == "artifact":
            self.source = self._resolve_source(raw, field, problems, base_dir)
            self.caption = raw.get("caption") or ""
            if raw.get("focus") is not None:
                self.focus = Rect.from_json(raw["focus"], "%s.focus" % field, problems)
            if raw.get("fit") not in (None, "whole"):
                problems.append("%s.fit: expected 'whole', to show all of a wide or tall "
                                "picture, or nothing; got %r" % (field, raw["fit"]))
            elif raw.get("fit"):
                self.fit = "whole"
                if self.focus:
                    problems.append("%s: fit 'whole' and focus contradict each other" % field)
        elif self.type == "terminal":
            self._parse_terminal(raw, field, problems)
        elif self.type == "split":
            self._parse_split(raw, field, problems, base_dir)
        elif self.type in ("title", "cta"):
            if not self.title.strip():
                problems.append("%s.title: required for a %s scene" % (field, self.type))

        problems.extend(
            "%s: %s" % (field, problem)
            for problem in text_module.duplicates(self.on_screen(), self.voice)
        )

        # Filled by resolve_timeline().
        self.voice_duration = 0.0
        # Seconds between the start of the scene and its voice; None until the
        # timeline is laid out, and then possibly negative.
        self.voice_at = None  # type: Optional[float]
        self.voice_delay = 0.0
        self.duration = 0.0
        self.start_time = 0.0

    # ------------------------------------------------------------------
    def _take_accent(self, raw: Dict[str, Any], name: str, field: str,
                     problems: List[str]) -> str:
        """Strip the ``*accent*`` marks from a text and remember the word."""
        text = getattr(self, name)
        marked = _ACCENT_RE.findall(text)
        plain = _ACCENT_RE.sub(r"\1", text)
        accent = raw.get("%s_accent" % name) or (marked[0] if marked else "")
        if len(marked) > 1 or (accent and len(str(accent).split()) != 1):
            problems.append("%s.%s: one accent word at most, the identity's rule"
                            % (field, name))
        elif accent:
            if not any(same_word(word, accent) for word in plain.split()):
                problems.append("%s.%s_accent: %r is not a word of it"
                                % (field, name, accent))
            self.accent[name] = accent
        return plain

    def _resolve_source(
        self, raw: Dict[str, Any], field: str, problems: List[str], base_dir: str
    ) -> Optional[str]:
        source = raw.get("source")
        if not isinstance(source, str) or not source.strip():
            problems.append("%s.source: required for a %s scene" % (field, self.type))
            return None
        path = Path(source)
        if not path.is_absolute():
            path = Path(base_dir) / path
        path = path.resolve()
        if not path.is_file():
            problems.append("%s.source: file not found: %s" % (field, path))
            return None
        return str(path)

    def _parse_capture(
        self, raw: Dict[str, Any], field: str, problems: List[str], base_dir: str
    ) -> None:
        self.source = self._resolve_source(raw, field, problems, base_dir)
        try:
            self.start = parse_timecode(raw.get("in", 0), "%s.in" % field)
        except PlanError as exc:
            problems.extend(exc.problems)
        end = None
        if "out" not in raw:
            problems.append("%s.out: required for a capture scene" % field)
        else:
            try:
                end = parse_timecode(raw.get("out"), "%s.out" % field)
            except PlanError as exc:
                problems.extend(exc.problems)
        if end is not None:
            self.end = end
            if end <= self.start:
                problems.append(
                    "%s: out (%s) must be after in (%s)"
                    % (field, format_timecode(end), format_timecode(self.start))
                )
        fit = raw.get("fit", "contain")
        if fit not in ("contain", "fill", "whole"):
            problems.append(
                "%s.fit: expected 'contain' or 'fill' (fill crops around the "
                "focus area so the proof fills the frame), or 'whole' to keep all "
                "of a wide recording, however small; got %r" % (field, fit)
            )
        else:
            self.fit = fit
        if raw.get("zoom") is not None:
            self.zoom = Rect.from_json(raw["zoom"], "%s.zoom" % field, problems)
        if raw.get("focus") is not None:
            self.focus = Rect.from_json(raw["focus"], "%s.focus" % field, problems)
            if self.zoom is not None:
                problems.append(
                    "%s: zoom and focus cannot both be set -- zoom throws the "
                    "surroundings away, focus keeps them and only decides what "
                    "must fill the frame" % field
                )
            if raw.get("fit") in ("contain", "whole"):
                problems.append(
                    "%s: fit '%s' and focus contradict each other -- it shows "
                    "the whole frame, focus asks for one area to fill it"
                    % (field, raw["fit"])
                )
        clicks = raw.get("clicks") or []
        if not isinstance(clicks, list):
            problems.append("%s.clicks: expected a list of {at, x, y}" % field)
            clicks = []
        for click_index, click in enumerate(clicks):
            parsed = Click.from_json(click, "%s.clicks[%d]" % (field, click_index),
                                     problems)
            if parsed:
                self.clicks.append(parsed)
        masks = raw.get("masks") or []
        if not isinstance(masks, list):
            problems.append("%s.masks: expected a list of rectangles" % field)
            masks = []
        for mask_index, mask in enumerate(masks):
            rect = Rect.from_json(mask, "%s.masks[%d]" % (field, mask_index), problems)
            if rect:
                self.masks.append(rect)

    def _parse_terminal(
        self, raw: Dict[str, Any], field: str, problems: List[str]
    ) -> None:
        lines = raw.get("lines")
        if not isinstance(lines, list) or not lines:
            problems.append("%s.lines: expected a non-empty list" % field)
            return
        for line_index, line in enumerate(lines):
            line_field = "%s.lines[%d]" % (field, line_index)
            if isinstance(line, str):
                self.lines.append(TerminalLine(line, None, "output"))
                continue
            if not isinstance(line, dict):
                problems.append("%s: expected a string or an object" % line_field)
                continue
            text = line.get("text")
            if not isinstance(text, str):
                problems.append("%s.text: expected a string" % line_field)
                continue
            at = line.get("at")
            if at is not None:
                try:
                    at = parse_timecode(at, "%s.at" % line_field)
                except PlanError as exc:
                    problems.extend(exc.problems)
                    at = None
            kind = line.get("kind", "output")
            if kind not in ("command", "output", "result"):
                problems.append(
                    "%s.kind: expected command, output or result" % line_field
                )
                kind = "output"
            self.lines.append(TerminalLine(text, at, kind))

    def _parse_split(
        self, raw: Dict[str, Any], field: str, problems: List[str], base_dir: str
    ) -> None:
        panels = raw.get("panels")
        if not isinstance(panels, list) or len(panels) != 2:
            problems.append(
                "%s.panels: expected exactly two panels (the before and the after)"
                % field
            )
            return
        for panel_index, panel in enumerate(panels):
            panel_field = "%s.panels[%d]" % (field, panel_index)
            if not isinstance(panel, dict):
                problems.append("%s: expected an object" % panel_field)
                continue
            source = self._resolve_source(panel, panel_field, problems, base_dir)
            at = 0.0
            if panel.get("at") is not None:
                try:
                    at = parse_timecode(panel["at"], "%s.at" % panel_field)
                except PlanError as exc:
                    problems.extend(exc.problems)
            label = panel.get("label") or ""
            if not isinstance(label, str):
                problems.append("%s.label: expected a string" % panel_field)
                label = ""
            fit = panel.get("fit", "fill")
            if fit not in ("contain", "fill"):
                problems.append(
                    "%s.fit: expected 'contain' or 'fill'" % panel_field
                )
                fit = "fill"
            focus = None
            if panel.get("focus") is not None:
                focus = Rect.from_json(panel["focus"], "%s.focus" % panel_field, problems)
            masks = [Rect.from_json(mask, "%s.masks[%d]" % (panel_field, index), problems)
                     for index, mask in enumerate(panel.get("masks") or [])]
            if source:
                self.panels.append(Panel(source, at, label, fit, focus,
                                         [mask for mask in masks if mask]))

    # ------------------------------------------------------------------
    def on_screen(self) -> List[Tuple[str, str]]:
        """Every string this scene burns into the picture, with its field name.

        Used to enforce "never show the same sentence twice": the spoken line
        is already on screen as a caption, so a title repeating it is a defect.
        """
        pairs = [("label", self.label), ("headline", self.headline),
                 ("title", self.title), ("subtitle", self.subtitle),
                 ("caption", self.caption)]
        for index, panel in enumerate(self.panels):
            pairs.append(("panels[%d].label" % index, panel.label))
        for overlay in self.overlays:
            pairs.append((overlay.kind, overlay.text()))
        return [(name, value) for name, value in pairs if value and value.strip()]

    def content_duration(self) -> float:
        """Intrinsic length of the scene's material, before voice is measured."""
        if self.type == "capture":
            return max(0.0, self.end - self.start)
        if self.type == "terminal" and self.lines:
            reveals = [line.at for line in self.lines if line.at is not None]
            return max(reveals) + 0.6 if reveals else 0.0
        return 0.0

    def is_proof(self) -> bool:
        return self.type in PROOF_TYPES

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "id": self.id,
            "type": self.type,
            "evidence": self.evidence,
            "start_time": round(self.start_time, 3),
            "duration": round(self.duration, 3),
            "voice_duration": round(self.voice_duration, 3),
        }
        data.update(label=self.label, title=self.title, subtitle=self.subtitle,
                    headline=self.headline,
                    min_duration=self.min_duration, max_duration=self.max_duration,
                    tail=self.tail)
        for name, word in self.accent.items():
            data["%s_accent" % name] = word
        for overlay in self.overlays:
            data.setdefault(overlay.kind, []).append(overlay.to_dict())
        if self.push_in is not None:
            data["push_in"] = self.push_in
        if self.type == "split":
            data["panels"] = [panel.to_dict() for panel in self.panels]
        if self.type == "terminal":
            data["lines"] = [dict(text=line.text, at=line.at, kind=line.kind)
                             for line in self.lines]
        if self.type == "artifact":
            data.update(source=self.source, caption=self.caption)
            if self.fit == "whole":
                data["fit"] = self.fit
            if self.focus:
                data["focus"] = self.focus.to_dict()
        if self.voice:
            data["voice"] = self.voice
        if self.type == "capture":
            data["source"] = self.source
            data["in"] = format_timecode(self.start)
            data["out"] = format_timecode(self.end)
            if not (self.focus and self.fit == "contain"):
                # The default, which a plan with a focus may not spell out: what is
                # written here is read again by the QA and by the Studio.
                data["fit"] = self.fit
            if self.zoom:
                data["zoom"] = self.zoom.to_dict()
            if self.focus:
                data["focus"] = self.focus.to_dict()
            if self.masks:
                data["masks"] = [mask.to_dict() for mask in self.masks]
            if self.clicks:
                data["clicks"] = [click.to_dict() for click in self.clicks]
        return data


DEFAULT_VOICE = "javert"
MIN_VOICE_SPEED, MAX_VOICE_SPEED = 0.9, 1.2


def _local_path(raw: Dict, key: str, field: str, problems: List[str],
                base_dir) -> Optional[str]:
    """An optional path, resolved against the plan's own folder."""
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        problems.append("%s.%s: expected a path string" % (field, key))
        return None
    candidate = Path(value).expanduser()
    return str(candidate if candidate.is_absolute() else Path(base_dir) / candidate)


def _music(raw: Any, problems: List[str], base_dir) -> Optional[Dict]:
    """A music bed: a local file, and proof that it may be used.

    CC0 only. TikTok removes the sound of a video over a track it can claim,
    and a promotional post is no place to argue about a licence.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        problems.append("music: expected an object with file, licence and source")
        return None
    music = {"file": _local_path(raw, "file", "music", problems, base_dir)}
    if raw.get("file") is None:
        problems.append("music.file: expected a path to a local audio file")
    if str(raw.get("licence", "")).strip().upper() not in ("CC0", "CC0 1.0", "CC0-1.0"):
        problems.append("music.licence: only CC0 is accepted, got %r" % raw.get("licence"))
    music["licence"] = "CC0"
    for key in ("title", "source"):
        value = raw.get(key)
        if not isinstance(value, str) or not value.strip():
            problems.append("music.%s: expected a string (it goes in post.md)" % key)
            value = ""
        music[key] = value.strip()
    gain = raw.get("gain_db", 0)
    if isinstance(gain, bool) or not isinstance(gain, (int, float)) or not -20 <= gain <= 6:
        problems.append("music.gain_db: expected -20 to 6")
        gain = 0
    music["gain_db"] = gain
    return music if music["file"] else None


class EditPlan(object):
    """A validated plan. Constructing it is the validation."""

    def __init__(self, raw: Dict[str, Any], base_dir: str, path: Optional[str] = None):
        problems = []  # type: List[str]
        self.path = path
        self.base_dir = base_dir
        self.raw = raw
        self.overlaps = []  # type: List[float]

        if not isinstance(raw, dict):
            raise PlanError(["the plan must be a JSON object"])

        version = raw.get("version")
        if version != 1:
            problems.append("version: expected 1, got %r" % (version,))

        self.project = raw.get("project") or "democut"
        if not isinstance(self.project, str) or not _SLUG_RE.match(self.project):
            problems.append("project: expected a short lowercase slug, got %r" % (self.project,))
            self.project = "democut"

        self.language = raw.get("language", "fr")
        if not isinstance(self.language, str):
            problems.append("language: expected a string such as 'fr'")
            self.language = "fr"

        self.preset = raw.get("preset", presets.DEFAULT)
        if not isinstance(self.preset, str):
            problems.append("preset: expected a preset name")
            self.preset = presets.DEFAULT

        # Shown on the end card. The repository the viewer should look up.
        self.repo = raw.get("repo", "democut")
        if not isinstance(self.repo, str) or len(self.repo) > 48:
            problems.append("repo: expected a short string, got %r" % (self.repo,))
            self.repo = "democut"
        self.repo = self.repo.strip()

        # The words somebody types to find this video. Never drawn: it is checked.
        self.keyword = raw.get("keyword") or ""
        if not isinstance(self.keyword, str) or len(self.keyword) > platforms.MAX_KEYWORD:
            problems.append("keyword: expected a string of at most %d characters"
                            % platforms.MAX_KEYWORD)
            self.keyword = ""
        self.keyword = " ".join(self.keyword.split())

        # Free text stamped on every frame, e.g. "DEMO SYNTHETIQUE".
        self.source_label = raw.get("source_label") or ""
        if not isinstance(self.source_label, str):
            problems.append("source_label: expected a string")
            self.source_label = ""

        voice_raw = raw.get("voice")
        voice = voice_raw or {}
        if not isinstance(voice, dict):
            problems.append("voice: expected an object with name and rate")
            voice = {}
        # Which fields the plan set explicitly, as opposed to falling back to
        # a default -- a brand profile only fills in what is missing here.
        self.explicit = {
            "voice_name": isinstance(voice_raw, dict) and "name" in voice_raw,
            "voice_rate": isinstance(voice_raw, dict) and "rate" in voice_raw,
            "voice_engine": isinstance(voice_raw, dict) and "engine" in voice_raw,
            "source_label": bool(raw.get("source_label")),
        }
        self.voice_name = voice.get("name", DEFAULT_VOICE)
        self.voice_rate = voice.get("rate", 180)
        if not isinstance(self.voice_name, str):
            problems.append("voice.name: expected a string")
            self.voice_name = DEFAULT_VOICE
        if not isinstance(self.voice_rate, int) or isinstance(self.voice_rate, bool):
            problems.append("voice.rate: expected an integer (words per minute)")
            self.voice_rate = 180
        elif not 100 <= self.voice_rate <= 300:
            problems.append("voice.rate: expected 100-300 words per minute")
            self.voice_rate = max(100, min(300, self.voice_rate))

        # Which synthesiser to use; "auto" picks what the current OS offers.
        self.voice_engine = voice.get("engine", "auto")
        if self.voice_engine not in VOICE_ENGINES:
            problems.append("voice.engine: expected one of %s, got %r"
                            % (", ".join(VOICE_ENGINES), self.voice_engine))
            self.voice_engine = "auto"
        # Tempo after synthesis, pitch untouched. None leaves it to the engine.
        self.voice_speed = voice.get("speed")
        if self.voice_speed is not None and (
                isinstance(self.voice_speed, bool)
                or not isinstance(self.voice_speed, (int, float))
                or not MIN_VOICE_SPEED <= self.voice_speed <= MAX_VOICE_SPEED):
            problems.append("voice.speed: expected %.2f to %.2f, got %r"
                            % (MIN_VOICE_SPEED, MAX_VOICE_SPEED, self.voice_speed))
            self.voice_speed = None
        # Narration supplied by the user: one file per scene, or one take.
        self.voice_dir = _local_path(voice, "dir", "voice", problems, base_dir)
        self.voice_file = _local_path(voice, "file", "voice", problems, base_dir)

        self.music = _music(raw.get("music"), problems, base_dir)
        self.post = post_module.parse(raw.get("post"), problems)
        self.end_card = endcard.parse(raw.get("end_card"), problems, base_dir)
        self.episode = episode_module.parse(raw.get("episode"), problems)
        self.length = lengths.parse(raw.get("length"), problems)
        # The look, within bounds. The command line and democut.style.json are
        # merged in by the CLI, so what is here afterwards is what was drawn.
        self.style_notices = []  # type: List[str]
        self.style = style_module.parse(raw.get("style"), problems, self.style_notices)

        scenes_raw = raw.get("scenes")
        if not isinstance(scenes_raw, list) or not scenes_raw:
            raise PlanError(problems + ["scenes: expected a non-empty list"])

        self.scenes = []  # type: List[Scene]
        for index, scene_raw in enumerate(scenes_raw):
            if not isinstance(scene_raw, dict):
                problems.append("scenes[%d]: expected an object" % index)
                continue
            self.scenes.append(Scene(index, scene_raw, problems, base_dir))

        # An area hidden in one scene is private in all of them: a panel frozen
        # from the same recording gets the same masks unless it sets its own.
        for scene in self.scenes:
            for panel in scene.panels:
                if panel.masks:
                    continue
                known = {}  # type: Dict[Tuple, Rect]
                for other in self.scenes:
                    if other.source and other.source == panel.source:
                        known.update({(m.x, m.y, m.w, m.h): m for m in other.masks})
                panel.masks = list(known.values())

        seen = set()
        for scene in self.scenes:
            if scene.id in seen:
                problems.append("scenes: duplicate id %r" % scene.id)
            seen.add(scene.id)

        if self.scenes and not self.scenes[0].voice:
            problems.append("scenes[0]: the hook scene needs a voice line")
        if not any(scene.is_proof() for scene in self.scenes):
            problems.append(
                "scenes: no proof scene (capture, terminal or artifact) -- a demo "
                "must show something the viewer can check"
            )
        if self.scenes and self.scenes[-1].type != "cta":
            problems.append("scenes: the last scene must be a cta")

        # Optional A/B hook candidates: standalone scenes, never concatenated
        # into the main timeline. `democut hooks` renders each on its own so
        # an editor can compare them without paying for a full render.
        self.hook_variants = []  # type: List[Scene]
        variants_raw = raw.get("hook_variants")
        if variants_raw is not None:
            if not isinstance(variants_raw, list) or not variants_raw:
                problems.append("hook_variants: expected a non-empty list")
            else:
                seen_variants = set()
                for vindex, variant_raw in enumerate(variants_raw):
                    field = "hook_variants[%d]" % vindex
                    if not isinstance(variant_raw, dict):
                        problems.append("%s: expected an object" % field)
                        continue
                    own = []  # type: List[str]
                    variant = Scene(vindex, variant_raw, own, base_dir)
                    problems.extend("hook_variants" + problem[len("scenes"):]
                                    if problem.startswith("scenes[") else problem
                                    for problem in own)
                    if not variant.voice:
                        problems.append("%s: a hook variant needs a voice line" % field)
                    if variant.id in seen_variants:
                        problems.append("hook_variants: duplicate id %r" % variant.id)
                    seen_variants.add(variant.id)
                    self.hook_variants.append(variant)

        if problems:
            raise PlanError(problems)

        resolve_timeline(self)
        for variant in self.hook_variants:
            measure_duration(variant, 30)

    # ------------------------------------------------------------------
    @classmethod
    def load(cls, path: str) -> "EditPlan":
        with open(path, "r", encoding="utf-8") as handle:
            try:
                raw = json.load(handle)
            except ValueError as exc:
                raise PlanError(["%s is not valid JSON: %s" % (path, exc)])
        return cls(raw, base_dir=str(Path(path).resolve().parent), path=path)

    @property
    def total_duration(self) -> float:
        """Length of the finished video, transition overlaps included.

        ``overlaps[i]`` is how long scene *i* and scene *i+1* are on screen at
        the same time. The FFmpeg engine cuts hard and leaves it empty; the
        motion engine fills it, and every timing downstream -- caption cues,
        narration placement, QA's duration gate -- follows from here.
        """
        overlap = sum(self.overlaps)
        return round(sum(scene.duration for scene in self.scenes) - overlap, 6)

    def voice_scenes(self) -> List[Scene]:
        return [scene for scene in self.scenes if scene.voice]

    def hook_end(self) -> float:
        return self.scenes[0].duration if self.scenes else 0.0

    def proof_start(self) -> Optional[float]:
        for scene in self.scenes:
            if scene.is_proof():
                return scene.start_time
        return None

    def unsourced_numbers(self) -> List[Dict[str, str]]:
        """Voice lines that state a figure without pointing at a source.

        Not fatal -- it downgrades QA to ``needs_review`` so a human looks.
        """
        found = []
        for scene in self.scenes:
            numbers = re.findall(r"\d+(?:[.,]\d+)?\s*%?", scene.voice)
            if not numbers:
                continue
            if _SOURCE_HINT_RE.search(scene.evidence):
                continue
            found.append(
                {
                    "scene": scene.id,
                    "numbers": ", ".join(n.strip() for n in numbers),
                    "evidence": scene.evidence,
                }
            )
        return found

    def on_screen_text(self) -> List[Tuple[str, str]]:
        """Every string the render burns in, including the global source label."""
        pairs = [("source_label", self.source_label)] if self.source_label else []
        for scene in self.scenes + self.hook_variants:
            pairs.extend(
                ("%s.%s" % (scene.id, field), value)
                for field, value in scene.on_screen()
            )
        return pairs

    def deaccented_labels(self) -> List[Dict[str, str]]:
        """On-screen French words written without their accents.

        Nothing in the renderer strips accents, so this is always an authoring
        slip -- but it is the kind a human only spots on a rendered frame.
        """
        found = []
        for field, value in self.on_screen_text():
            for written, expected in text_module.missing_accents(value):
                found.append({"field": field, "found": written, "expected": expected})
        return found

    def editorial_warnings(self) -> List[str]:
        """Soft editorial checks (reported, never silently ignored)."""
        warnings = []
        for item in self.deaccented_labels():
            warnings.append(
                "%s writes %r without its accents, expected %r"
                % (item["field"], item["found"], item["expected"])
            )
        hook_end = self.hook_end()
        if hook_end >= MAX_HOOK_END:
            warnings.append(
                "hook runs to %.2fs, aim for under %.1fs"
                % (hook_end, MAX_HOOK_END)
            )
        proof_start = self.proof_start()
        if proof_start is None:
            warnings.append("no proof scene")
        elif proof_start >= MAX_PROOF_START:
            warnings.append(
                "first proof starts at %.2fs, aim for under %.1fs"
                % (proof_start, MAX_PROOF_START)
            )
        for item in self.unsourced_numbers():
            warnings.append(
                "scene %s states a figure (%s) with no source in its evidence"
                % (item["scene"], item["numbers"])
            )
        for variant in self.hook_variants:
            if variant.duration >= MAX_HOOK_END:
                warnings.append(
                    "hook variant %s runs to %.2fs, aim for under %.1fs"
                    % (variant.id, variant.duration, MAX_HOOK_END)
                )
        return warnings

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "version": 1,
            "project": self.project,
            "language": self.language,
            "preset": self.preset,
            "repo": self.repo,
            "keyword": self.keyword,
            "source_label": self.source_label,
            "voice": {"name": self.voice_name, "rate": self.voice_rate,
                      "engine": self.voice_engine, "speed": self.voice_speed,
                      "dir": self.voice_dir, "file": self.voice_file},
            "music": self.music,
            "post": self.post,
            "end_card": self.end_card,
            "episode": self.episode,
            "style": self.style,
            "total_duration": round(self.total_duration, 3),
            "hook_end": round(self.hook_end(), 3),
            "proof_start": round(self.proof_start() or 0.0, 3),
            "scenes": [scene.to_dict() for scene in self.scenes],
        }
        if self.length != lengths.SHORT:
            data["length"] = self.length
        if self.hook_variants:
            data["hook_variants"] = [variant.to_dict() for variant in self.hook_variants]
        return data


def measure_duration(scene: Scene, fps: int) -> float:
    """How long one scene needs, independent of its place on any timeline."""
    frame = 1.0 / fps
    duration = max(
        scene.min_duration,
        scene.content_duration(),
        scene.voice_duration + (scene.tail if scene.voice_duration else 0.0)
        + scene.voice_delay,
    )
    if scene.max_duration:
        duration = min(duration, scene.max_duration)
    # Round up to a whole frame so concatenated segments stay in step.
    duration = round(round(duration / frame + 0.4999) * frame, 6)
    scene.duration = max(duration, frame * 2)
    return scene.duration


def resolve_timeline(plan: EditPlan, fps: int = 30,
                     overlaps: Optional[Sequence[float]] = None) -> None:
    """Lay the scenes on a timeline, snapping every boundary to a whole frame.

    Called once at load (voice durations unknown, so content/minimum lengths
    win) and again after the voice-over is measured.

    ``overlaps[i]`` is the length of the transition between scene *i* and scene
    *i+1*, in seconds. A transition plays both scenes at once, so the next
    scene starts that much earlier -- the same arithmetic Remotion's
    ``TransitionSeries`` does. Pass nothing for hard cuts.
    """
    overlap_list = [float(value) for value in (overlaps or [])]
    plan.overlaps = overlap_list
    cursor = 0.0
    for index, scene in enumerate(plan.scenes):
        duration = measure_duration(scene, fps)
        scene.start_time = round(cursor, 6)
        cursor = round(cursor + duration, 6)
        if index < len(overlap_list):
            cursor = round(cursor - overlap_list[index], 6)


def place_voices(plan: EditPlan, lead_in: float, fps: int = 30) -> bool:
    """Lay the voices end to end over the scenes; True if a scene changed length.

    Scenes overlap for the length of a transition, voices never may: a line that
    overruns its scene pushes the next one back. A line that starts early, under
    the end of the picture before it, ends early too. Either way its scene is
    measured again around it. One scene at a time, front to back: that moves
    everything after it, so a shift read further on would be stale. Every voice but
    the first starts on a whole frame, so that what comes before a scene moves it
    and never changes it.
    """
    free_at = None  # type: Optional[float]
    for scene in plan.scenes:
        if not scene.voice_duration:
            continue
        begin = scene.start_time + lead_in
        if free_at is not None:
            begin = max(free_at, begin - MAX_VOICE_LEAD)
            begin = scene.start_time + math.ceil(
                (begin - scene.start_time) * fps - 0.001) / float(fps)
        scene.voice_at = round(begin - scene.start_time, 6)
        delay = round(scene.voice_at - lead_in, 6)
        if abs(delay - scene.voice_delay) > 1e-6:
            scene.voice_delay = delay
            return True
        free_at = begin + scene.voice_duration + VOICE_GAP
    return False
