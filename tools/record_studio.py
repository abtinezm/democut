#!/usr/bin/env python3
"""Films the real Studio being used, for the video in which DemoCut presents itself.

    python tools/record_studio.py

The real server runs on a folder of its own, a headless Chrome opens the Studio, and
every gesture goes through the browser's own input: files dropped, a comment typed, a
look changed, a render started and watched to its end. The picture is what Chrome sends
to its DevTools (see ``democut/film.py``), at the pace it was drawn: nothing is sped up
or redrawn, and no window or desktop is filmed. Two waits of the render are shortened by a
plain cut, and the cuts are listed with the marks.

One thing is added. A headless browser has no pointer, so an arrow is laid over the page,
moved by the very mouse events the page receives.

It writes, all ignored by git:

    rushes/studio-session.mp4     the recording, 1440x900, 30 fps, silent
    rushes/studio-session.json    when each gesture happened, and where it was on screen
    rushes/studio-video.mp4       the video the Studio made during the recording
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from chrome import Chrome                               # noqa: E402
from democut import film                                # noqa: E402
from studio_tour import QUIET, Studio                   # noqa: E402

RUSHES = ROOT / "rushes"
SIZE = (1440, 900)
INPUT = ROOT / "examples" / "cli" / "cli-evidence.txt"
PLAN = ROOT / "examples" / "cli" / "edit-plan.json"
# The plan of the example names no look: it is pasted in the look of the house.
STYLE = {"look": "salle-de-montage", "accent": "volt", "base": "ink"}
NOTE = "montre la commande en grand"


def without(frames: List[Tuple[float, str]], cuts: List[Tuple[float, float]]) -> List[Tuple[float, str]]:
    """The frames once those moments are taken out. What was on screen when one ends opens the rest."""
    for start, end in sorted(cuts, reverse=True):
        inside = [name for at, name in frames if start <= at <= end]
        frames = ([one for one in frames if one[0] < start] + [(start, name) for name in inside[-1:]]
                  + [(at - (end - start), name) for at, name in frames if at > end])
    return frames


class Camera(film.Camera, Chrome):
    """The camera of ``democut/film.py``, with marks and cuts."""

    def __init__(self, room: Path):
        super().__init__(room, *SIZE)
        self.marks = {}         # type: Dict[str, Dict[str, Any]]
        self.cuts = []          # type: List[Tuple[float, float]]
        self.at = (760.0, 470.0)

    def finish(self, target: Path) -> float:
        first, end = self.frames[0][0], self.stop()
        end -= sum(after - before for before, after in self.cuts)
        frames = without(self.frames, [(first + before, first + after) for before, after in self.cuts])
        for mark in self.marks.values():
            mark["at"] = round(mark["at"] - sum(max(0.0, min(mark["at"], after) - before)
                                                for before, after in self.cuts if mark["at"] > before), 2)
        self.develop(frames, end, target)
        return end - first

    # -- the hand ----------------------------------------------------------------------------

    def mark(self, name: str, selector: Optional[str] = None) -> None:
        """Notes when something happened and, given a selector, where."""
        found = {"at": round(self.now(), 2)}     # type: Dict[str, Any]
        if selector:
            found["box"] = self.run(
                "(() => { const r = document.querySelector(%s).getBoundingClientRect();"
                " return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width),"
                " h: Math.round(r.height)}; })()" % json.dumps(selector))
        self.marks[name] = found
        print("%6.2f  %s  %s" % (found["at"], name, found.get("box", "")), flush=True)

    def click(self, selector: str) -> None:
        self.move(*self._middle(selector))
        self.button("mousePressed")
        self.button("mouseReleased")

    def write(self, selector: str, text: str) -> None:
        """Letter by letter, at the speed of somebody who types well."""
        self.click(selector)
        self.mark("typing", selector)
        for letter in text:
            self.send("Input.insertText", text=letter)
            self.pause(0.075 if letter == " " else 0.04)

    def drop(self, paths: List[Path], x: float, y: float) -> None:
        """Files brought from outside the window and let go of over the page."""
        data = {"items": [], "files": [str(path) for path in paths], "dragOperationsMask": 1}
        self.at = (30.0, 860.0)
        self.send("Input.dispatchDragEvent", type="dragEnter", x=self.at[0], y=self.at[1], data=data)
        for at_x, at_y in self.path(x, y):
            self.send("Input.dispatchDragEvent", type="dragOver", x=at_x, y=at_y, data=data)
        self.pause(0.5)
        self.send("Input.dispatchDragEvent", type="drop", x=x, y=y, data=data)

    def quiet(self, seconds: float = 120) -> None:
        self.wait(QUIET, seconds)


def session(page: Camera, url: str) -> None:
    """From an empty Studio to a finished video, in one go."""
    page.go(url)
    page.wait("document.querySelector('.home .three') !== null", 30)
    page.quiet()
    page.run(film.LAID % json.dumps(page.at))
    page.pause(0.6)

    page.start()
    page.pause(0.7)
    page.mark("drop")
    page.drop([INPUT], 720, 450)
    page.wait("document.querySelector('.track .strip.paper') !== null", 30)
    page.mark("dropped", ".track")
    page.pause(0.8)
    page.click("#write")
    page.wait("document.querySelector('.cards') !== null", 60)
    page.mark("story", ".cards")
    page.quiet()
    page.mark("proposed", ".cards")
    page.pause(1.6)
    page.click("#paste-open")
    page.click("#paste")
    page.send("Input.insertText", text=json.dumps(
        dict(json.loads(PLAN.read_text(encoding="utf-8")), style=STYLE), ensure_ascii=False, indent=2))
    page.pause(0.4)
    page.click("#import")
    page.wait("document.querySelectorAll('.card').length > 4", 60)
    page.mark("imported", ".cards")
    page.pause(0.5)

    page.mark("comment", ".card .note-field")
    page.write(".card .note-field input", NOTE)
    page.pause(0.25)
    page.key("Enter", "Enter", 13)
    page.wait("document.querySelector('.card .note') !== null", 20)
    page.mark("commented", ".card")
    page.pause(0.7)

    page.click("[href$='/style']")
    page.wait("document.querySelector('main.s-style') !== null", 20)
    page.quiet()
    page.mark("style", ".stage")
    page.pause(0.7)
    for key in ("accentflash", "basepaper"):
        page.mark("press-" + key, "[data-key=%s]" % key)
        page.click("[data-key=%s]" % key)
        page.mark("clicked-" + key)
        page.pause(0.4)
        page.quiet()
        page.mark(key, ".stage .phone")
        page.pause(0.7)

    page.mark("press-render", "[data-key=go]")
    page.click("[data-key=go]")
    page.wait("document.querySelector('.live') !== null", 30)
    page.mark("render", ".live")
    waiting = page.now() + 2.0
    page.wait("/image [1-9]/i.test((document.querySelector('.live') || document.body).textContent)", 600)
    page.cuts.append((waiting, max(waiting, page.now())))
    page.mark("drawing", ".live")
    drawn = page.now() + 10.0
    page.wait("document.querySelector('.result .post .acts, .problem') !== null", 600)
    if page.run("document.querySelector('.problem') !== null"):
        raise RuntimeError("the render failed: " + page.run("document.querySelector('.problem').textContent"))
    page.cuts.append((drawn, max(drawn, page.now() - 2.5)))
    page.mark("done", ".watch .phone")
    page.pause(6.5)
    page.mark("press-copy", ".copyable .btn")
    page.click(".copyable .btn")
    page.wait("document.querySelector('.toast') !== null", 10)
    page.mark("copied", ".copyable")
    page.pause(1.8)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=RUSHES / "studio-session.mp4")
    target = parser.parse_args().out.resolve()
    (ROOT / "out").mkdir(exist_ok=True)
    # A folder of its own each time: the last one may still be held by the system.
    room = Path(tempfile.mkdtemp(prefix="studio-session-", dir=str(ROOT / "out")))
    frames = room / "frames"
    frames.mkdir()
    target.parent.mkdir(parents=True, exist_ok=True)
    with Studio(str(room / "projects")) as studio, Camera(frames) as page:
        try:
            session(page, studio.url)
        except Exception:
            page.shot(room / "stopped.png")
            raise
        seconds = page.finish(target)
        complaints = page.said
    made = max((room / "projects").glob("*/outputs/*/final.mp4"), key=lambda path: path.stat().st_mtime)
    shutil.copyfile(str(made), str(target.with_name("studio-video.mp4")))
    target.with_suffix(".json").write_text(json.dumps(
        {"seconds": round(seconds, 2), "frames": len(page.frames), "size": list(SIZE),
         "cuts": [{"at": round(before, 2), "seconds": round(after - before, 2)} for before, after in page.cuts],
         "marks": page.marks}, indent=1) + "\n", encoding="utf-8")
    shutil.rmtree(str(room), ignore_errors=True)
    print("%s  %.1f s, %d frames drawn" % (target, seconds, len(page.frames)))
    print("\n".join(complaints) or "the page complained about nothing")
    return 0


if __name__ == "__main__":
    sys.exit(main())
