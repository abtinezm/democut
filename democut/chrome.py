"""A headless Chrome driven over its DevTools protocol, with the standard library only.

Remotion brings one for the renderer; without it, the Chrome, Edge or Chromium of
this computer does. :mod:`democut.webshot` photographs a product's page with it and
``tools/chrome.py`` walks through the Studio as a user would.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

from democut import activity, desktop
from democut import platform_support as plat

SHELLS = ("chrome-headless-shell", "chrome-headless-shell.exe")
LOADING = ("Network.requestWillBeSent", "Network.loadingFinished", "Network.loadingFailed",
           "Network.dataReceived")


def find(os_name: Optional[str] = None) -> Optional[Path]:
    """The browser Remotion brought, else the one the user has, else None."""
    given = os.environ.get("DEMOCUT_CHROME")
    if given:
        return Path(given) if Path(given).is_file() else None
    shells = desktop.CODE / "motion" / "node_modules" / ".remotion" / "chrome-headless-shell"
    for name in SHELLS:
        for path in sorted(shells.rglob(name), reverse=True):
            if path.is_file():
                return path
    os_name = os_name or plat.current_os()
    if os_name == plat.MACOS:
        places = [folder / (name + ".app") / "Contents" / "MacOS" / name
                  for name in desktop.MAC_BROWSERS
                  for folder in (Path("/Applications"), Path.home() / "Applications")]
    elif os_name == plat.WINDOWS:
        places = [Path(path) for path in map(plat._expand, desktop.WINDOWS_BROWSERS) if path]
    else:
        places = [Path(path) for path in map(shutil.which, desktop.LINUX_BROWSERS) if path]
    return next((path for path in places if path.is_file()), None)


class Socket(object):
    """The client half of RFC 6455 that DevTools needs: text messages, no extensions."""

    def __init__(self, url: str):
        where = urlsplit(url)
        self.link = socket.create_connection((where.hostname, where.port), 30)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.link.sendall(("GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n"
                           "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
                           "Sec-WebSocket-Version: 13\r\n\r\n"
                           % (where.path, where.netloc, key)).encode("ascii"))
        self.stream = self.link.makefile("rb")
        if b"101" not in self.stream.readline():
            raise RuntimeError("Chrome refused the connection")
        while self.stream.readline().strip():
            pass

    def send(self, text: str) -> None:
        data, mask = text.encode("utf-8"), os.urandom(4)
        size = len(data)
        head = (struct.pack(">BB", 0x81, 0x80 | size) if size < 126 else
                struct.pack(">BBH", 0x81, 0xFE, size) if size < 65536 else
                struct.pack(">BBQ", 0x81, 0xFF, size))
        # One big XOR: a loop over the bytes of an upload takes seconds.
        pad = (mask * (size // 4 + 1))[:size]
        hidden = (int.from_bytes(data, "big") ^ int.from_bytes(pad, "big")).to_bytes(size, "big")
        self.link.sendall(head + mask + hidden)

    def receive(self, timeout: float) -> Optional[str]:
        self.link.settimeout(timeout)
        whole = b""
        while True:
            try:
                first, second = self.stream.read(2)
            except (socket.timeout, ValueError):
                return None
            size = second & 0x7F
            if size == 126:
                size = struct.unpack(">H", self.stream.read(2))[0]
            elif size == 127:
                size = struct.unpack(">Q", self.stream.read(8))[0]
            self.link.settimeout(60)
            data = self.stream.read(size)
            if first & 0x0F in (0, 1):
                whole += data
                if first & 0x80:
                    return whole.decode("utf-8")


class Chrome(object):
    """``patience``: the seconds it may take to answer one question."""

    patience = 60.0

    def __init__(self, width: int, height: int, scale: float = 1.0,
                 options: Sequence[str] = ()):
        self.size, self.scale, self.options = (width, height), scale, list(options)
        self.home = Path(tempfile.mkdtemp(prefix="democut-chrome-"))
        self.process = None     # type: Optional[subprocess.Popen]
        self.socket = None      # type: Optional[Socket]
        self.count = 0
        self.said = []          # type: List[str]
        self.asked = set()      # type: set     # what the page is waiting for
        self.fed = 0.0          # when it last got a piece of it

    def __enter__(self) -> "Chrome":
        try:
            self._start()
        except BaseException:
            self.__exit__()
            raise
        return self

    def _start(self) -> None:
        browser = find()
        if browser is None:
            raise RuntimeError("no browser was found")
        self.process = subprocess.Popen(
            [str(browser)] + ([] if browser.name in SHELLS else ["--headless=new"])
            + ["--remote-debugging-port=0", "--user-data-dir=%s" % self.home,
               "--no-first-run", "--hide-scrollbars", "--window-size=1920,1400", "--mute-audio",
               "--autoplay-policy=no-user-gesture-required"] + self.options + ["about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        told = self.home / "DevToolsActivePort"
        limit = time.monotonic() + 30
        while not (told.is_file() and told.read_text(encoding="utf-8").strip()):
            if time.monotonic() > limit or self.process.poll() is not None:
                raise RuntimeError("Chrome did not start")
            time.sleep(0.05)
        port = told.read_text(encoding="utf-8").split()[0]
        # Never through the user's own proxy: this is this computer.
        with build_opener(ProxyHandler({})).open(
                "http://127.0.0.1:%s/json/list" % port, timeout=30) as reply:
            pages = json.loads(reply.read().decode("utf-8"))
        self.socket = Socket(next(page["webSocketDebuggerUrl"] for page in pages
                                  if page["type"] == "page"))
        for domain in ("Page", "Runtime", "DOM", "Log", "Network"):
            self.send(domain + ".enable")
        self.resize(*self.size)

    def __exit__(self, *_: Any) -> None:
        if self.process:
            self.process.kill()
            self.process.wait()
        if self.socket:
            self.socket.link.close()
        shutil.rmtree(str(self.home), ignore_errors=True)

    def _event(self, message: Dict[str, Any]) -> None:
        """What the page complained about, kept for the caller."""
        name, given = message.get("method"), message.get("params", {})
        if name == "Page.javascriptDialogOpening":      # it would stop everything
            self.tell("Page.handleJavaScriptDialog", accept=False)
        if name == LOADING[0]:
            self.asked.add(given["requestId"])
        elif name in LOADING[1:3]:
            self.asked.discard(given["requestId"])
        elif name == LOADING[3]:
            self.fed = time.monotonic()
        if name == "Runtime.exceptionThrown":
            told = given["exceptionDetails"]
            self.said.append("exception: " + str(told.get("exception", {}).get(
                "description", told.get("text"))))
        elif name == "Log.entryAdded" and given["entry"]["level"] == "error":
            self.said.append("log: %s %s" % (given["entry"]["text"], given["entry"].get("url", "")))
        elif name == "Runtime.consoleAPICalled" and given["type"] == "error":
            self.said.append("console: " + " ".join(
                str(item.get("value", item.get("description"))) for item in given["args"]))

    def tell(self, method: str, session: Optional[str] = None, **params: Any) -> None:
        """Said without waiting for the answer: from the middle of an event, one cannot."""
        self.count += 1
        self.socket.send(json.dumps(dict({"id": self.count, "method": method, "params": params},
                                         **({"sessionId": session} if session else {}))))

    def send(self, method: str, **params: Any) -> Dict[str, Any]:
        self.count += 1
        mine = self.count
        self.socket.send(json.dumps({"id": mine, "method": method, "params": params}))
        limit = time.monotonic() + self.patience
        while time.monotonic() < limit:
            if activity.current():
                activity.current().check()
            text = self.socket.receive(self.patience)
            if text is None:
                break
            message = json.loads(text)
            if message.get("id") == mine:
                if "error" in message:
                    raise RuntimeError("%s: %s" % (method, message["error"]["message"]))
                return message["result"]
            self._event(message)
        raise RuntimeError("Chrome did not answer %s" % method)

    def resize(self, width: int, height: int) -> None:
        self.size = (width, height)
        self.send("Emulation.setDeviceMetricsOverride", width=width, height=height,
                  deviceScaleFactor=self.scale, mobile=False)

    def go(self, url: str) -> None:
        self.send("Page.navigate", url=url)

    def run(self, script: str) -> Any:
        """The value of an expression; a promise is waited for."""
        done = self.send("Runtime.evaluate", expression=script, awaitPromise=True,
                         returnByValue=True, userGesture=True)
        if "exceptionDetails" in done:
            told = done["exceptionDetails"]
            raise RuntimeError(told.get("exception", {}).get("description", told["text"]))
        return done["result"].get("value")

    def wait(self, script: str, seconds: float = 30, every: float = 0.1) -> Any:
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            found = self.run("(() => { const v = (%s); return v instanceof Node ? true : v; })()"
                             % script)
            if found:
                return found
            time.sleep(every)
        raise RuntimeError("never came true: %s\n%s" % (script, "\n".join(self.said[-5:])))

    def settle(self, most: float, still: float = 1.2) -> bool:
        """Until the page is there, waits for nothing more and has stopped changing its words.

        A page built by its scripts is "complete" long before it shows anything. False when
        ``most`` seconds were not enough: some pages never rest.
        """
        until, before, since = time.monotonic() + most, None, time.monotonic()
        while time.monotonic() < until:
            try:
                seen = self.run(
                    "[location.href, document.readyState, document.getElementsByTagName('*').length,"
                    " (document.body || {innerText: ''}).innerText.length]")
            except RuntimeError as exc:
                if type(exc) is not RuntimeError:
                    raise
                seen = None             # it is going to another page
            # A page that listens to its server always has a question or two open.
            if (seen is None or seen != before or seen[0] == "about:blank" or seen[1] != "complete"
                    or len(self.asked) > 2):
                before, since = seen, time.monotonic()
            elif time.monotonic() - max(since, self.fed) >= still:
                return True
            time.sleep(0.15)
        return False

    def shot(self, target: Path, clear: bool = False) -> Path:
        if clear:
            self.send("Emulation.setDefaultBackgroundColorOverride", color={
                "r": 0, "g": 0, "b": 0, "a": 0})
        # Counted from the top of the page, wherever it is scrolled to.
        seen = self.send("Page.getLayoutMetrics")["cssLayoutViewport"]
        data = self.send("Page.captureScreenshot", format="png", clip={
            "x": seen["pageX"], "y": seen["pageY"], "width": self.size[0], "height": self.size[1], "scale": 1})["data"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(base64.b64decode(data))
        return target
