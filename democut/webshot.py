"""Photograph a public page with a browser this computer already has.

A real browser runs the page's scripts, so the page is treated as hostile: it
gets an empty profile that is thrown away, the browser's own sandbox stays on,
and its only way out is a small proxy here that opens HTTPS connections to the
public internet and to nothing else. What a page asks of the router, of another
program on this computer or of a private network is refused, whatever name it
uses, because the check is made on the address actually connected to.

Nothing is installed: without a browser there is no picture, and a note says so.
"""

from __future__ import annotations

import select
import socket
import socketserver
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, NamedTuple

from democut import activity, chrome, ffmpeg, webpage

LOADS, SETTLES = 20.0, 2.0  # seconds: a page may go on loading, and its first animation ends
PATIENCE = 30.0             # for one answer of the page: its own scripts may never let go
MAX_CONNECTION = 90.0
THUMB = (54, 48)
EVEN = 10                   # a page whose lightest and darkest greys are this close is empty
MAX_CHARS = 60000


class View(NamedTuple):
    name: str
    width: int              # as the page sees it
    height: int
    scale: float


PHONE = View("phone", 540, 960, 2)          # 1080x1920: a vertical video, edge to edge
DESKTOP = View("desktop", 1024, 1400, 1.5)      # tall enough to be read in a vertical video
FURTHER = 0.86              # of a screen down, for the second picture of a phone
OPTIONS = ("--no-default-browser-check", "--disable-extensions", "--disable-sync",
           "--disable-background-networking", "--disable-component-update",
           "--deny-permission-prompts", "--disable-quic",
           "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
           # <-loopback>: this computer too is only reached through the proxy, which refuses.
           "--proxy-bypass-list=<-loopback>")


class NoPicture(RuntimeError):
    """There will be no picture of this page, and why."""


class Seen(NamedTuple):
    pictures: Dict[str, Path]
    title: str
    text: str               # what a visitor reads, scripts included


# --------------------------------------------------------------------------
# The way out
# --------------------------------------------------------------------------

class _Door(socketserver.StreamRequestHandler):
    """``CONNECT host:443`` to a public address. Anything else is refused."""
    timeout = 20

    def handle(self) -> None:
        try:
            words = self.rfile.readline(2048).decode("latin-1").split()
            for _ in range(100):
                if self.rfile.readline(8192) in (b"\r\n", b"\n", b""):
                    break
            if len(words) != 3 or words[0] != "CONNECT":
                self.wfile.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
            host, _, port = words[1].rpartition(":")
            try:
                beyond = public(host.strip("[]"), int(port))
            except (OSError, ValueError, webpage.PageError):
                self.wfile.write(b"HTTP/1.1 502 Refused\r\nContent-Length: 0\r\n\r\n")
                return
            with beyond:
                self.wfile.write(b"HTTP/1.1 200 OK\r\n\r\n")
                self._relay(beyond)
        except OSError:
            pass

    def _relay(self, beyond: socket.socket) -> None:
        ends = {self.connection: beyond, beyond: self.connection}
        until = time.monotonic() + MAX_CONNECTION
        while time.monotonic() < until:
            ready, _, _ = select.select(list(ends), [], [], 5)
            for one in ready:
                data = one.recv(65536)
                if not data:
                    return
                ends[one].sendall(data)


def public(host: str, port: int) -> socket.socket:
    """A connection to a machine that is on the public internet."""
    if port != 443:
        raise webpage.PageError("refused: only the usual HTTPS port is used")
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for item in found:
        webpage.check_address(item[4][0])
    problem = OSError("no address for %s" % host)
    for family, kind, protocol, _, address in found:
        link = socket.socket(family, kind, protocol)
        link.settimeout(20)
        try:
            link.connect(address)
            return link
        except OSError as exc:
            link.close()
            problem = exc
    raise problem


class _Proxy(socketserver.ThreadingTCPServer):
    daemon_threads = True
    request_queue_size = 64

    def handle_error(self, request, client_address) -> None:
        pass                # a page that closes a connection is nobody's business


@contextmanager
def way_out() -> Iterator[int]:
    """The port of the proxy, for as long as pictures are taken."""
    server = _Proxy(("127.0.0.1", 0), _Door)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                     daemon=True).start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


# --------------------------------------------------------------------------
# The pictures
# --------------------------------------------------------------------------

def empty(path: Path) -> bool:
    """One even colour: the page never drew itself."""
    size = THUMB[0] * THUMB[1]
    _, grey, _ = ffmpeg.ffmpeg(
        ["-i", str(path), "-vf", "scale=%d:%d:flags=area,format=gray" % THUMB, "-frames:v", "1",
         "-f", "rawvideo", "pipe:1"], binary_stdout=True)
    return len(grey) < size or max(grey) - min(grey) < EVEN


def _pause(seconds: float) -> None:
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if activity.current():
            activity.current().check()
        time.sleep(0.1)


def _load(page: chrome.Chrome, url: str) -> None:
    page.go(url)
    page.settle(LOADS)
    _pause(SETTLES / 2)


def take(url: str, folder: Path, port: int = 0) -> Seen:
    """Pictures of the page in ``folder``: a phone's first two screens, a computer's first.

    Raises :class:`NoPicture` when there is none.
    """
    webpage._check(url)
    if chrome.find() is None:
        raise NoPicture("no picture of the site: no browser was found (Chrome, Edge, Chromium)")
    if not port:
        with way_out() as port:
            return take(url, folder, port)
    options = OPTIONS + ("--proxy-server=http://127.0.0.1:%d" % port,)
    found, title, words = {}, "", ""
    try:
        for view in (PHONE, DESKTOP):
            with chrome.Chrome(view.width, view.height, view.scale, options) as page:
                page.patience = PATIENCE
                page.send("Browser.setDownloadBehavior", behavior="deny")
                _load(page, url)
                if page.run("location.protocol") != "https:":
                    raise NoPicture("no picture of the site: the page did not load")
                found[view.name] = page.shot(folder / (view.name + ".png"))
                if view is not PHONE:
                    continue
                title, words = page.run(
                    "[document.title, (document.body || {innerText: ''}).innerText]"
                    ".map((said) => String(said).slice(0, %d))" % MAX_CHARS)
                if page.run("document.documentElement.scrollHeight > 1.8 * innerHeight"):
                    page.run("scrollTo({top: %g * innerHeight, behavior: 'instant'})" % FURTHER)
                    _pause(SETTLES / 2)
                    found["phone-2"] = page.shot(folder / "phone-2.png")
    except (OSError, RuntimeError, ValueError) as exc:
        if isinstance(exc, (activity.Cancelled, NoPicture)):
            raise
        if not found:
            raise NoPicture("no picture of the site: the page did not load")
    seen = {name: path for name, path in found.items() if not empty(path)}
    if not seen:
        raise NoPicture("no picture of the site: the page stays empty")
    return Seen(seen, title, words)
