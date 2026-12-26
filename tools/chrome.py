"""The browser of :mod:`democut.chrome`, with a user's hands: mouse, keyboard, files.

It draws the Studio's icons and walks through the Studio as somebody would. Nothing
to install, any OS.

    with Chrome(1440, 900) as page:
        page.go("http://127.0.0.1:4777/")
        page.wait("document.querySelector('main')")
        page.shot(Path("home.png"))
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import chrome                                                   # noqa: E402


class Chrome(chrome.Chrome):
    def __enter__(self) -> "Chrome":
        if chrome.find() is None:
            raise SystemExit("no Chrome yet: render one video first, or set DEMOCUT_CHROME")
        super().__enter__()
        return self

    def _middle(self, selector: str) -> List[float]:
        self.wait("document.querySelector(%s)" % json.dumps(selector))
        return self.run(
            "(() => { const e = document.querySelector(%s); e.scrollIntoView({block: 'nearest'});"
            " const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2];"
            " })()" % json.dumps(selector))

    def click(self, selector: str) -> None:
        """With the mouse, where the element is: what covers it gets the click."""
        x, y = self._middle(selector)
        self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        for kind in ("mousePressed", "mouseReleased"):
            self.send("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def hover(self, selector: str) -> None:
        x, y = self._middle(selector)
        self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)

    def rest(self) -> None:
        """Takes the pointer off everything that answers to it."""
        self.send("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)

    def type(self, selector: str, text: str) -> None:
        """Replaces what the field holds."""
        self.click(selector)
        self.run("document.querySelector(%s).select()" % json.dumps(selector))
        self.send("Input.insertText", text=text)

    def key(self, key: str, code: str = "", number: int = 0, modifiers: int = 0) -> None:
        # A form is sent by the character, not by the key.
        typed = {"text": "\r"} if key == "Enter" and not modifiers else {}
        for kind in ("keyDown" if typed else "rawKeyDown", "keyUp"):
            self.send("Input.dispatchKeyEvent", type=kind, key=key, code=code or key,
                      windowsVirtualKeyCode=number, modifiers=modifiers,
                      **(typed if kind == "keyDown" else {}))

    def files(self, selector: str, paths: List[Path]) -> None:
        """What the file dialog would have given."""
        for left in range(4, -1, -1):
            root = self.send("DOM.getDocument")["root"]["nodeId"]
            node = self.send("DOM.querySelector", nodeId=root, selector=selector)["nodeId"]
            try:
                self.send("DOM.setFileInputFiles", nodeId=node,
                          files=[str(path) for path in paths])
                return
            except RuntimeError:        # the page drew itself again in between
                if not left:
                    raise
                time.sleep(0.2)
