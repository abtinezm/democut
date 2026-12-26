"""Drives WebKit, the engine of Safari, with the same words as ``chrome.py``. macOS only.

The window is a small Swift program, ``webkit.swift``, built into ``out/`` with the compiler of
the Xcode command line tools when its source has changed. Clicks and keys are real events, so
what Safari only allows during a click (a sound, the clipboard) is really tried.
"""

import json
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

from chrome import Chrome

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(__file__).with_suffix(".swift")
BUILT = ROOT / "out" / "webkit-driver"
# The keys of a Mac keyboard, by name: the character they give and their number.
KEYS = {"Enter": ("\r", 36), "Escape": ("\x1b", 53), "Tab": ("\t", 48), "ArrowDown": ("", 125),
        "ArrowUp": ("", 126), "ArrowLeft": ("", 123), "ArrowRight": ("", 124),
        "k": ("k", 40), "z": ("z", 6), "?": ("?", 43), "1": ("1", 18)}


def build() -> Path:
    if not BUILT.is_file() or BUILT.stat().st_mtime < SOURCE.stat().st_mtime:
        BUILT.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["swiftc", "-O", "-swift-version", "5", str(SOURCE), "-o", str(BUILT)],
                       check=True)
    return BUILT


class WebKit(Chrome):
    """The same page, seen by the other engine."""

    def __init__(self, width: int, height: int):
        self.size = (width, height)
        self.count, self.said = 0, []       # type: int, List[str]
        self.answers = queue.Queue()        # type: queue.Queue

    def __enter__(self) -> "WebKit":
        self.process = subprocess.Popen(
            [str(build()), str(self.size[0]), str(self.size[1])], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8")
        threading.Thread(target=self._listen, daemon=True).start()
        self.answers.get(timeout=30)
        return self

    def __exit__(self, *_: Any) -> None:
        self.process.kill()
        self.process.wait()

    def _listen(self) -> None:
        for line in self.process.stdout:
            told = json.loads(line)
            if "said" in told:
                self.said.append(told["said"])
            else:
                self.answers.put(told)

    def order(self, what: str, **given: Any) -> Any:
        self.count += 1
        self.process.stdin.write(json.dumps(dict(given, id=self.count, do=what)) + "\n")
        self.process.stdin.flush()
        limit = time.monotonic() + 60
        while True:
            told = self.answers.get(timeout=max(0.1, limit - time.monotonic()))  # type: Dict
            if told.get("id") == self.count:
                if "error" in told:
                    raise RuntimeError("%s: %s" % (what, told["error"]))
                return told["value"]

    def send(self, method: str, **params: Any) -> Dict[str, Any]:
        if method != "Input.insertText":
            raise RuntimeError("WebKit has no " + method)
        self.order("text", text=params["text"])
        return {}

    def resize(self, width: int, height: int) -> None:
        self.size = (width, height)
        self.order("size", width=width, height=height)
        self.wait("innerWidth === %d && innerHeight === %d" % self.size, 10)

    def go(self, url: str) -> None:
        self.order("go", url=url)
        time.sleep(0.3)

    def run(self, script: str) -> Any:
        return json.loads(self.order("run", script=script))

    def click(self, selector: str) -> None:
        x, y = self._middle(selector)
        self.order("click", x=x, y=y)

    def hover(self, selector: str) -> None:
        x, y = self._middle(selector)
        self.order("move", x=x, y=y)

    def rest(self) -> None:
        self.order("move", x=2, y=2)

    def key(self, key: str, code: str = "", number: int = 0, modifiers: int = 0) -> None:
        characters, at = KEYS[key]
        self.order("key", characters=characters, code=at, command=bool(modifiers))

    def files(self, selector: str, paths: List[Path]) -> None:
        self.order("files", paths=[str(path) for path in paths])
        self.run("document.querySelector(%s).click()" % json.dumps(selector))

    def drop(self, paths: List[Path], x: int = 400, y: int = 400) -> None:
        """Files or folders let go over the page, as from the Finder."""
        self.order("drop", paths=[str(path) for path in paths], x=x, y=y)

    def shot(self, target: Path, clear: bool = False) -> Path:
        target.parent.mkdir(parents=True, exist_ok=True)
        self.order("shot", target=str(target))
        return target
