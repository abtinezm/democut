"""Film a page being used, from its address: a public site, or an app of this computer.

The browser of :mod:`democut.chrome` opens the page and every gesture goes through its own
input: the wheel, the mouse, the keys. The picture is what the browser draws, at the pace it
is drawn (``Page.startScreencast``); nothing is sped up or redrawn. Two things are laid over
it, moved by the events the page receives: a pointer, which a headless browser lacks, and a
ring where it presses.

A public page is watched, never written to. It is only reached through the proxy of
:mod:`democut.webshot`, it may ask for things but send none (no form, no upload, no
WebSocket), nothing is downloaded, and a password is never typed there. A page of this
computer (``http://localhost:3000``) is the user's own app and works as in their browser.
"""

from __future__ import annotations

import base64
import json
import math
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple
from urllib.parse import urlsplit

from democut import activity, chrome, ffmpeg, web_assets, webpage, webshot
from democut import platform_support as plat

FPS = 30
MOST_SECONDS, MOST_STEPS = 90.0, 30
STAYS = 1.2                 # seconds on screen after a gesture, for whoever watches
RUSHED = 0.35               # the same in a rehearsal
OPENS = 60.0                # seconds a page may take before filming: a 3D editor is a big download
LOOKS, APPEARS = 6.0, 20.0  # seconds to look for what a step names, and for what it waits for
WHEEL, FAST = 900, 5000     # pixels a second
TOUR_STEP, TOUR_MOST = 0.62, 9      # of a screen, and how many
LISTED = 60
DOES = ("wait", "scroll", "click", "hover", "type", "press", "drag")
LOCAL = ("localhost", "127.0.0.1", "::1")

VIEWS = {
    "tall": webshot.View("tall", 820, 1024, 2),         # the window of a vertical video
    "phone": webshot.View("phone", 540, 960, 2),        # edge to edge
    "wide": webshot.View("wide", 1280, 800, 2),         # for what needs a computer's screen
}

KEYS = {"Enter": 13, "Tab": 9, "Escape": 27, "Backspace": 8, "Delete": 46, "Home": 36, "End": 35,
        "PageUp": 33, "PageDown": 34, "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39,
        "ArrowDown": 40, "Space": 32}
HELD = {"Alt": 1, "Control": 2, "Meta": 4, "Shift": 8}

# What sends something, or may. Images, scripts and styles are not even asked about.
SENDERS = ("Document", "XHR", "Fetch", "Ping", "Other")
ASKS = ("GET", "HEAD", "OPTIONS")

# A pointer over every page the tab goes to, and links that stay in that tab.
LAID = """(() => {
  const place = %s;
  const make = (name, given, inside) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', name);
    for (const key in given) node.setAttribute(key, given[key]);
    if (inside) inside.append(node);
    return node;
  };
  const lay = () => {
    if (window !== window.top || document.querySelector('#democut-pointer')) return;
    const over = {position: 'fixed', left: '0', top: '0', pointerEvents: 'none', margin: '0', padding: '0'};
    const sheet = document.createElement('div'), ring = document.createElement('div');
    sheet.id = 'democut-pointer';
    Object.assign(sheet.style, over, {width: '0', height: '0', border: '0', overflow: 'visible', zIndex: 2147483647});
    Object.assign(ring.style, over, {width: '44px', height: '44px', borderRadius: '50%%', opacity: '0',
      boxSizing: 'border-box', border: '3px solid #0D0D0F', boxShadow: '0 0 0 2px #fff, inset 0 0 0 2px #fff'});
    const arrow = make('svg', {width: 30, height: 38, viewBox: '0 0 15 19'});
    make('path', {d: 'M1 1v14.2l3.6-3.3 2.3 5.5 2.6-1.1-2.3-5.4H12z', fill: '#0D0D0F', stroke: '#fff',
      'stroke-width': 1.3, 'stroke-linejoin': 'round'}, arrow);
    Object.assign(arrow.style, over, {filter: 'drop-shadow(0 2px 3px #0006)',
      transform: `translate(${place[0]}px, ${place[1]}px)`});
    sheet.append(ring, arrow);
    document.documentElement.append(sheet);
    // An open dialog is above every z-index: the pointer goes above it again.
    if (sheet.showPopover) {
      sheet.popover = 'manual';
      let open = -1;
      const rise = () => { const now = document.querySelectorAll(':modal, :popover-open').length;
        if (now === open) return;
        if (sheet.matches(':popover-open')) sheet.hidePopover();
        sheet.showPopover();
        open = document.querySelectorAll(':modal, :popover-open').length; };
      rise();
      setInterval(rise, 60);
    }
    for (const name of ['mousemove', 'dragenter', 'dragover', 'drop']) addEventListener(name, (event) => {
      arrow.style.transform = `translate(${event.clientX}px, ${event.clientY}px)`; }, true);
    addEventListener('mousedown', (event) => {
      const at = `translate(${event.clientX - 22}px, ${event.clientY - 22}px)`;
      ring.animate([{opacity: 1, transform: at + ' scale(.35)'}, {opacity: 0, transform: at + ' scale(1.25)'}],
        {duration: 520, easing: 'cubic-bezier(.2,.7,.3,1)'});
    }, true);
  };
  document.readyState === 'loading' ? addEventListener('DOMContentLoaded', lay) : lay();
})()"""
SAME_TAB = """(() => {
  addEventListener('click', (event) => {
    const link = event.composedPath().find((node) => node.tagName === 'A' && node.target);
    if (link) link.target = '_self';
  }, true);
  window.open = (url) => { if (url) location.href = url; return null; };
})()"""
# DevTools cannot refuse a WebSocket: to the page, the connection fails.
NO_SOCKET = """(() => {
  globalThis.WebSocket = class extends EventTarget {
    constructor(url) {
      super();
      Object.assign(this, {url: String(url), readyState: 3, bufferedAmount: 0, protocol: '', extensions: ''});
      setTimeout(() => { for (const kind of ['error', 'close']) {
        const event = kind === 'close' ? new CloseEvent(kind, {code: 1006}) : new Event(kind);
        if (this['on' + kind]) this['on' + kind](event);
        this.dispatchEvent(event);
      } });
    }
    send() {}
    close() {}
  };
  Object.assign(globalThis.WebSocket, {CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3});
})()"""

# How a person names what they see: by its words, then by its label; a CSS selector works too.
HANDS = """(() => {
  const CAN = 'a[href],button,input:not([type=hidden]),textarea,select,summary,canvas,video,[role=button],'
    + '[role=tab],[role=menuitem],[role=option],[role=switch],[role=checkbox],[role=radio],[role=link],'
    + '[role=slider],[contenteditable=""],[contenteditable=true],[onclick]';
  // What only takes the keyboard may be a whole region: then its parts are what can be used.
  const can = (node) => node.matches(CAN) || node.matches('[tabindex]:not([tabindex="-1"])') && !node.querySelector(CAN)
    || painted(node);
  // A hidden choice, and its label drawn as the button.
  const painted = (node) => Boolean(node.tagName === 'LABEL' && node.control
    && /^(radio|checkbox|file)$/.test(node.control.type) && !shown(node.control));
  const every = (root) => [...root.querySelectorAll('*')].flatMap((node) => node.shadowRoot
    ? [node, ...every(node.shadowRoot)] : [node]);
  const tidy = (said) => String(said || '').replace(/\\s+/g, ' ').trim();
  const box = (node) => { const r = node.getBoundingClientRect();
    return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)}; };
  const shown = (node) => { const r = node.getBoundingClientRect(), style = getComputedStyle(node);
    return r.width > 2 && r.height > 2 && style.visibility === 'visible' && +style.opacity > 0.05
      && r.right > 0 && r.left < innerWidth && !node.closest('[inert],[aria-hidden=true]')
      && (!node.checkVisibility || node.checkVisibility()); };
  const inside = (node) => { const r = node.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; };
  const names = (node) => [node.getAttribute('aria-label'), node.innerText, node.placeholder,
    ...[...(node.labels || [])].map((label) => label.innerText), node.title, node.alt,
    /^(submit|button|reset)$/.test(node.type) ? node.value : ''].map(tidy).filter(Boolean);
  const find = (target) => {
    const wanted = tidy(target).toLowerCase(), nodes = every(document).filter(shown);
    const first = (list) => list.find(inside) || list[0];
    const usable = nodes.filter(can);
    const words = nodes.filter((node) => [...node.childNodes].some((child) => child.nodeType === 3 && tidy(child.data)));
    const ways = [(name) => name === wanted, (name) => name.startsWith(wanted), (name) => name.includes(wanted)];
    for (const way of ways) for (const list of [usable, words]) {
      const found = list.filter((node) => names(node).some((name) => way(name.toLowerCase())));
      // The smallest one that says it: a card around a button says it too.
      const best = first(found.filter((node) => !found.some((other) => other !== node && node.contains(other))));
      if (best) return best;
    }
    try { return first([...document.querySelectorAll(target)].filter(shown)) || null; } catch (_) { return null; }
  };
  const path = (node) => {
    if (node.id && document.querySelectorAll('#' + CSS.escape(node.id)).length === 1) return '#' + CSS.escape(node.id);
    const parts = [];
    for (let at = node; at && at.parentElement; at = at.parentElement) {
      if (at.id && at !== node && document.querySelectorAll('#' + CSS.escape(at.id)).length === 1) {
        parts.unshift('#' + CSS.escape(at.id)); break; }
      const like = [...at.parentElement.children].filter((other) => other.tagName === at.tagName);
      parts.unshift(at.tagName.toLowerCase() + (like.length > 1 ? `:nth-of-type(${like.indexOf(at) + 1})` : ''));
    }
    return parts.join(' > ');
  };
  const where = (target) => {
    const node = find(target);
    if (!node) return null;
    let hold = node.parentElement;
    while (hold && hold !== document.body && !(hold.scrollHeight > hold.clientHeight + 4
      && /auto|scroll|overlay/.test(getComputedStyle(hold).overflowY))) hold = hold.parentElement;
    const around = hold && hold !== document.body && hold !== document.documentElement ? box(hold)
      : {x: 0, y: 0, w: innerWidth, h: innerHeight};
    // Over a map or a 3D view the wheel zooms: it turns beside them.
    const rolls = [.5, .75, .25, .92, .08].flatMap((down) => [.5, .85, .15].map((across) => {
      const top = Math.max(0, around.y), low = Math.min(innerHeight, around.y + around.h);
      const left = Math.max(0, around.x), right = Math.min(innerWidth, around.x + around.w);
      return {x: left + (right - left) * across, y: top + (low - top) * down}; })).find(({x, y}) => {
      const under = document.elementFromPoint(x, y);
      return under && (!hold || hold === document.body || hold.contains(under))
        && !under.closest('canvas,iframe,video,select,input[type=range],input[type=number]'); });
    const at = box(node), x = at.x + at.w / 2, y = at.y + at.h / 2;
    let over = document.elementFromPoint(x, y);
    while (over && over.shadowRoot && over.shadowRoot.elementFromPoint(x, y)
      && over.shadowRoot.elementFromPoint(x, y) !== over) over = over.shadowRoot.elementFromPoint(x, y);
    const label = over && over.closest('label');
    const own = !over || over === node || node.contains(over) || over.contains(node) || (label && label.control === node);
    return {box: at, around, rolls, covered: own ? '' : (names(over)[0] || over.tagName.toLowerCase()).slice(0, 60),
      kind: node.tagName.toLowerCase(), type: node.type || ''};
  };
  const list = (most) => {
    const nodes = every(document).filter((node) => shown(node) && can(node));
    return nodes.map((node) => ({node, near: inside(node)})).sort((a, b) => b.near - a.near).slice(0, most)
      .map(({node, near}) => { const name = (names(node)[0] || '').slice(0, 80);
        return {target: name && find(name) === node ? name : path(node), name,
          kind: painted(node) ? node.control.type : node.getAttribute('role') || (node.tagName === 'INPUT' ? node.type : node.tagName.toLowerCase()),
          in_view: near, box: box(node)}; });
  };
  const choose = (target, text) => {
    const node = find(target), wanted = tidy(text).toLowerCase();
    const option = [...node.options].find((item) => tidy(item.text).toLowerCase() === wanted || item.value === text);
    if (!option) return [...node.options].map((item) => tidy(item.text)).slice(0, 12);
    node.value = option.value;
    for (const kind of ['input', 'change']) node.dispatchEvent(new Event(kind, {bubbles: true}));
    return null;
  };
  const REFUSE = /^(reject|refuse|decline|deny)( all)?( cookies| optional cookies| non-essential( cookies)?)?$|^(use |allow |accept )?(only )?(strictly )?(necessary|essential)( cookies)?( only)?$|^(tout refuser|refuser|refuser tout|refuser les cookies|continuer sans accepter|interdire tous les cookies)$/i;
  const refuse = () => { const node = every(document).filter((one) => shown(one) && inside(one)
    && one.matches('button,a,[role=button]')).find((one) => names(one).some((name) => REFUSE.test(name.replace(/[^\\p{L} -]/gu, '').trim())));
    if (node) node.click();
    return Boolean(node); };
  return {where, list, choose, refuse, here: () => location.href,
    into: (target, block) => { const node = find(target);
      if (node) node.scrollIntoView({block, inline: 'nearest', behavior: 'smooth'}); },
    empty: (target) => { const node = find(target); if (node && node.select) node.select(); }};
})()"""


class NotFilmed(RuntimeError):
    """There is no recording, and why, in words whoever wrote the steps can act on."""


class Film(NamedTuple):
    video: Optional[Path]       # None after a rehearsal
    seconds: float
    picture: Path               # the page at the end
    gestures: List[Dict[str, Any]]
    things: List[Dict[str, Any]]        # what can be used from there
    title: str
    address: str                # where it ended
    notes: List[str]


# --------------------------------------------------------------------------
# The camera
# --------------------------------------------------------------------------

def listing(frames: List[Tuple[float, str]], end: float) -> str:
    """The frames as an FFmpeg concat list, each one held until the next was drawn.

    FFmpeg counts a picture's time in 25ths of a second and rounds to them, which is jerky and
    adds up. So one image of the recording is written as one 25th, and LISTED_AS undoes it.
    """
    first, drawn = frames[0][0], []        # type: float, List[Tuple[int, str]]
    for at, name in frames:
        image = int(round((at - first) * FPS))
        if drawn and drawn[-1][0] == image:     # two in the time of one: the newest is seen
            drawn.pop()
        drawn.append((image, name))
    last = max(drawn[-1][0] + 1, int(round((end - first) * FPS)))
    lines = ["ffconcat version 1.0"]
    for (image, name), after in zip(drawn, [image for image, _ in drawn[1:]] + [last]):
        lines += ["file '%s'" % name, "duration %.2f" % ((after - image) / 25.0)]
    # The demuxer only honours a duration that something follows.
    return "\n".join(lines + ["file '%s'" % drawn[-1][1]]) + "\n"


LISTED_AS = "settb=1/3000,setpts=PTS*25/%d,fps=%d" % (FPS, FPS)


class Camera(chrome.Chrome):
    """A Chrome whose every drawn frame is kept, with the hand of somebody unhurried."""

    def __init__(self, room: Path, width: int, height: int, scale: float = 1.0,
                 options: Sequence[str] = ()):
        # Without the switch, what is drawn is sharp and what is filmed is not.
        if scale != 1:
            options = list(options) + ["--force-device-scale-factor=%g" % scale]
        super().__init__(width, height, scale, options)
        self.room, self.rolling = room, False
        self.frames = []        # type: List[Tuple[float, str]]
        self.at = (width * 0.53, height * 0.52)

    def _event(self, message: Dict[str, Any]) -> None:
        if message.get("method") != "Page.screencastFrame":
            super()._event(message)
            return
        given = message["params"]
        self.tell("Page.screencastFrameAck", sessionId=given["sessionId"])
        if self.rolling:
            name = "%05d.jpg" % len(self.frames)
            (self.room / name).write_bytes(base64.b64decode(given["data"]))
            self.frames.append((float(given["metadata"]["timestamp"]), name))

    def start(self) -> None:
        self.rolling = True
        self.send("Page.startScreencast", format="jpeg", quality=95 if self.scale == 1 else 88,
                  everyNthFrame=1, maxWidth=int(self.size[0] * self.scale),
                  maxHeight=int(self.size[1] * self.scale))
        self.pause(0.3)

    def now(self) -> float:
        """The clock the frames are stamped with, from the first of them."""
        return time.time() - self.frames[0][0] if self.frames else 0.0

    def stop(self) -> float:
        """The time it ended."""
        end = time.time()
        self.send("Page.stopScreencast")
        self.rolling = False
        return end

    def develop(self, frames: List[Tuple[float, str]], end: float, target: Path) -> None:
        (self.room / "frames.txt").write_text(listing(frames, end), encoding="utf-8")
        ffmpeg.ffmpeg(["-f", "concat", "-i", str(self.room / "frames.txt"), "-vf",
                       LISTED_AS + ",scale=trunc(iw/2)*2:trunc(ih/2)*2:out_color_matrix=bt709:"
                       "out_range=tv,format=yuv420p",
                       "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                       "-c:v", "libx264", "-preset", "medium" if self.scale > 1 else "slow",
                       "-crf", "16" if self.scale > 1 else "14", "-movflags", "+faststart",
                       # The last picture, listed twice, would count its own time twice.
                       "-t", "%.3f" % max(1.0 / FPS, end - frames[0][0]), str(target)])

    # -- the hand ----------------------------------------------------------------------------

    def pause(self, seconds: float) -> None:
        """Waits in the page, so that its frames keep coming in."""
        self.run("new Promise((done) => setTimeout(done, %d))" % round(seconds * 1000))

    def path(self, x: float, y: float) -> Iterator[Tuple[float, float]]:
        (from_x, from_y), self.at = self.at, (x, y)
        steps = max(8, min(26, int(math.hypot(x - from_x, y - from_y) / 26)))
        for step in range(1, steps + 1):
            eased = (1 - math.cos(math.pi * step / steps)) / 2
            yield from_x + (x - from_x) * eased, from_y + (y - from_y) * eased
            self.pause(0.012)

    def move(self, x: float, y: float, **held: Any) -> None:
        for at_x, at_y in self.path(x, y):
            self.send("Input.dispatchMouseEvent", type="mouseMoved", x=at_x, y=at_y, **held)
        self.pause(0.12)

    def button(self, kind: str) -> None:
        self.send("Input.dispatchMouseEvent", type=kind, x=self.at[0], y=self.at[1],
                  button="left", clickCount=1)


def _options(port: int, ours: bool) -> List[str]:
    """How the browser reaches the page: through the proxy, or this computer directly."""
    around = "<-loopback>" + (";localhost;*.localhost;127.0.0.1;[::1]" if ours else "")
    drawn = ["--use-angle=metal"] if plat.current_os() == plat.MACOS else []    # 3D: 1 image a second without
    return [item for item in webshot.OPTIONS if not item.startswith("--proxy-bypass")] + drawn + [
        "--proxy-bypass-list=" + around, "--proxy-server=http://127.0.0.1:%d" % port]


class _Page(Camera):
    """The page being filmed. ``ours``: an app of this computer, free to send what it wants."""

    def __init__(self, room: Path, view: webshot.View, port: int, ours: bool, rushed: bool):
        super().__init__(room, view.width, view.height, view.scale, _options(port, ours))
        self.patience = webshot.PATIENCE
        self.ours, self.rushed = ours, rushed
        self.refused = set()    # type: set
        self.gestures = []      # type: List[Dict[str, Any]]
        self.notes = []         # type: List[str]

    # -- what the page may do ----------------------------------------------------------------

    def ready(self) -> None:
        self.send("Browser.setDownloadBehavior", behavior="deny")
        self.send("Page.addScriptToEvaluateOnNewDocument", source=LAID % json.dumps(self.at))
        self.send("Page.addScriptToEvaluateOnNewDocument", source=SAME_TAB)
        if not self.ours:
            self.send("Page.addScriptToEvaluateOnNewDocument", source=NO_SOCKET)
            self.send("Network.setBypassServiceWorker", bypass=True)
        self._watch()

    def _watch(self, session: Optional[str] = None) -> None:
        """Nothing goes out unseen, from the page or from the frames and workers it opens."""
        self.tell("Fetch.enable", session, patterns=[
            {"urlPattern": "*", "resourceType": kind} for kind in SENDERS])
        self.tell("Target.setAutoAttach", session, autoAttach=True, waitForDebuggerOnStart=True,
                  flatten=True)

    def _event(self, message: Dict[str, Any]) -> None:
        name, session = message.get("method"), message.get("sessionId")
        given = message.get("params", {})
        if name == "Fetch.requestPaused":
            asked = given["request"]
            if asked["method"].upper() in ASKS or self.ours and local(asked["url"]):
                self.tell("Fetch.continueRequest", session, requestId=given["requestId"])
            else:
                self.refused.add(urlsplit(asked["url"]).hostname or "")
                self.tell("Fetch.failRequest", session, requestId=given["requestId"],
                          errorReason="BlockedByClient")
        elif name == "Target.attachedToTarget":
            inner = given["sessionId"]
            self._watch(inner)
            self.tell("Page.enable", inner)
            self.tell("Network.enable", inner)
            if not self.ours:
                self.tell("Page.addScriptToEvaluateOnNewDocument", inner, source=NO_SOCKET)
                # Workers have no Page domain or window. Apply the guard in their
                # global scope before their own script can open a connection.
                self.tell("Runtime.evaluate", inner, expression=NO_SOCKET)
            self.tell("Runtime.runIfWaitingForDebugger", inner)
        elif session is None or name in chrome.LOADING:     # a worker's download is the page's too
            super()._event(message)

    # -- what somebody does ------------------------------------------------------------------

    def hands(self, call: str, *given: Any) -> Any:
        script = "%s.%s(%s)" % (HANDS, call, ", ".join(json.dumps(item) for item in given))
        for left in range(4, -1, -1):
            try:
                return self.run(script)
            except RuntimeError as exc:         # a click has just led to another page
                if type(exc) is not RuntimeError or not left:
                    raise
                self.pause(0.4)

    def pause(self, seconds: float) -> None:
        if self.rolling and self.now() + seconds > MOST_SECONDS:
            raise NotFilmed("the recording passed %d seconds: film it in several goes, or stay less "
                            "on each step" % MOST_SECONDS)
        until = time.monotonic() + seconds
        while True:
            if activity.current():
                activity.current().check()
            try:
                super().pause(max(0.0, until - time.monotonic()))
                return
            except RuntimeError as exc:         # the page it was waiting in is gone
                if type(exc) is not RuntimeError or time.monotonic() > until + 10:
                    raise
                time.sleep(0.05)

    def indoors(self) -> None:
        """An app of this computer may send what it wants, but only from this computer."""
        if self.ours:
            here = self.hands("here")
            if here.startswith("http") and not local(here):
                raise NotFilmed("the app led to %s, a public page: film that one from its own address"
                                % (urlsplit(here).hostname or here[:60]))

    def stay(self, seconds: float) -> None:
        self.pause(min(seconds, RUSHED) if self.rushed else seconds)

    def there(self, target: str, patience: float = LOOKS) -> Dict[str, Any]:
        until = time.monotonic() + patience
        while True:
            found = self.hands("where", target)
            if found:
                return found
            if time.monotonic() > until:
                break
            self.pause(0.25)
        names = ["« %s »" % item["name"] for item in self.hands("list", LISTED) if item["name"]]
        raise NotFilmed("nothing on the page is called %r. What can be used there: %s"
                        % (target[:80], ", ".join(names[:25]) or "nothing"))

    def wheel(self, distance: float, x: float, y: float) -> None:
        self.send("Input.synthesizeScrollGesture", x=x, y=y, yDistance=-distance,
                  speed=FAST if self.rushed else WHEEL, gestureSourceType="mouse", preventFling=True)
        self.pause(0.1)

    def bring(self, target: str, show: bool = False) -> Dict[str, Any]:
        """Scrolls as somebody would until it can be reached, and says where it is.

        No further than that, so that what the gesture changes stays in sight; to the middle to
        ``show`` it.
        """
        found = self.there(target)
        for _ in range(4):
            box, around = found["box"], found["around"]
            top = max(0, around["y"])
            tall = min(self.size[1], around["y"] + around["h"]) - top
            middle = box["y"] + min(box["h"], tall * 0.8) / 2.0
            if top + 0.1 * tall <= middle <= top + 0.9 * tall:
                return found
            rest = 0.45 if show else 0.2 if middle < top + tall / 2.0 else 0.8
            if found.get("rolls"):
                self.wheel(middle - (top + rest * tall), found["rolls"]["x"], found["rolls"]["y"])
            before, found = box, self.there(target)
            if found["box"] == before:      # the wheel does nothing there
                self.hands("into", target, "center" if show else "nearest")
                self.pause(0.2 if self.rushed else 0.8)
                return self.there(target)
        return found

    def middle(self, found: Dict[str, Any]) -> Tuple[float, float]:
        box = found["box"]
        return (min(self.size[0] - 1.0, max(0.0, box["x"] + box["w"] / 2.0)),
                min(self.size[1] - 1.0, max(0.0, box["y"] + box["h"] / 2.0)))

    def note(self, does: str, what: str, box: Optional[Dict[str, float]]) -> None:
        """When it happens, and where in the recording's own pixels."""
        done = {"at": round(self.now(), 2), "do": does, "what": what[:80]}   # type: Dict[str, Any]
        if box:
            left, top = max(0, box["x"]), max(0, box["y"])
            done["box"] = {
                "x": int(left * self.scale), "y": int(top * self.scale),
                "w": int(max(1, min(self.size[0], box["x"] + box["w"]) - left) * self.scale),
                "h": int(max(1, min(self.size[1], box["y"] + box["h"]) - top) * self.scale)}
        self.gestures.append(done)

    def strike(self, key: str) -> None:
        *held, last = key.split("+") if len(key) > 1 else [key]
        unknown = [item for item in held if item not in HELD]
        if unknown or not (last in KEYS or len(last) == 1):
            raise NotFilmed("%r is not a key: one character, or %s, after Control+, Shift+, Alt+ or "
                            "Meta+ if they are held" % (key[:30], ", ".join(KEYS)))
        modifiers = sum(HELD[item] for item in held)
        given = {"key": " " if last == "Space" else last, "modifiers": modifiers,
                 "windowsVirtualKeyCode": KEYS.get(last) or ord(last.upper()) & 0xFF}
        if last in KEYS:
            given["code"] = last
        elif last.isascii() and last.isalpha():
            given["code"] = "Key" + last.upper()
        typed = {"Enter": "\r", "Space": " "}.get(last, last if len(last) == 1 else "")
        if typed and not modifiers & ~HELD["Shift"]:
            given["text"] = typed
        self.send("Input.dispatchKeyEvent", type="keyDown" if "text" in given else "rawKeyDown", **given)
        given.pop("text", None)
        self.send("Input.dispatchKeyEvent", type="keyUp", **given)

    def _spot(self, step: Dict[str, Any], needed: bool = True
              ) -> Tuple[Optional[Tuple[float, float]], Optional[Dict[str, Any]], str]:
        """Where a step points at: what it names, or a point of the picture."""
        if "target" in step:
            found = self.bring(step["target"])
            if found["covered"]:
                self.notes.append("« %s » is under « %s », which got the gesture"
                                  % (step["target"][:60], found["covered"]))
            return self.middle(found), found, step["target"]
        if "at" in step:
            x, y = step["at"]["x"], step["at"]["y"]
            if x >= self.size[0] or y >= self.size[1]:
                raise NotFilmed("at: the page is %d by %d here" % self.size)
            return (x, y), None, "%d, %d" % (x, y)
        if needed:
            raise NotFilmed("%s needs a target, or a point in at" % step["do"])
        return None, None, ""

    def do(self, step: Dict[str, Any]) -> None:
        does, stays = step["do"], step.get("seconds", STAYS)
        if does == "wait":
            if "target" in step:
                self.there(step["target"], APPEARS)
            self.note("wait", step.get("target", ""), None)
            if "target" not in step:        # something loads: a rehearsal waits for it too
                self.pause(stays)
                return
        elif does == "scroll":
            if "target" in step:
                found = self.bring(step["target"], show=True)
                self.note("scroll", step["target"], found["box"])
            else:
                x, y = (step["at"]["x"], step["at"]["y"]) if "at" in step else self.at
                self.note("scroll", "", None)
                self.wheel(step.get("by", {}).get("y", self.size[1] * TOUR_STEP), x, y)
        elif does == "press":
            if "text" not in step:
                raise NotFilmed("press needs the key in text, like Enter or Control+K")
            self.note("press", step["text"], None)
            self.strike(step["text"])
        elif does == "type":
            self._type(step)
        else:
            spot, found, what = self._spot(step)
            box = found["box"] if found else None
            self.move(*spot)
            self.note(does, what, box or {"x": spot[0] - 30, "y": spot[1] - 30, "w": 60, "h": 60})
            if does == "click":
                self.button("mousePressed")
                self.button("mouseReleased")
            elif does == "drag":
                by = step.get("by")
                if not by:
                    raise NotFilmed("drag needs by: how far, in pixels, like {\"x\": 120, \"y\": 0}")
                self.button("mousePressed")
                self.move(min(self.size[0] - 1, max(0, spot[0] + by.get("x", 0))),
                          min(self.size[1] - 1, max(0, spot[1] + by.get("y", 0))),
                          button="left", buttons=1)
                self.button("mouseReleased")
        self.stay(stays)

    def _type(self, step: Dict[str, Any]) -> None:
        text = step.get("text", "")
        spot, found, what = self._spot(step, needed=False)
        if found and found["type"] == "password" and not self.ours:
            raise NotFilmed("a password is never typed in a public page")
        if spot:
            self.move(*spot)
            self.note("type", what, found["box"] if found else None)
            if found and found["kind"] == "select":
                left = self.hands("choose", what, text)
                if left:
                    raise NotFilmed("%r is not a choice of %r: %s" % (text[:60], what, ", ".join(left)))
                return
            self.button("mousePressed")
            self.button("mouseReleased")
            if found:
                self.hands("empty", what)
        else:
            self.note("type", "", None)
        for letter in text:
            if letter.isascii() and letter.isprintable():
                self.strike("Space" if letter == " " else letter)
            elif letter == "\n":
                self.strike("Enter")
            else:
                self.send("Input.insertText", text=letter)
            if not self.rushed:
                self.pause(0.075 if letter == " " else 0.04)

    def tour(self) -> None:
        """What a visitor sees first: down the page, a pause on each part."""
        self.move(self.size[0] * 0.96, self.size[1] * 0.6)      # off what is read
        self.stay(1.2)
        for _ in range(TOUR_MOST):
            left = self.run("Math.round(document.documentElement.scrollHeight - innerHeight - scrollY)")
            if left < 40:
                break
            before = self.run("scrollY")
            self.do({"do": "scroll", "by": {"y": min(left, self.size[1] * TOUR_STEP)}, "seconds": 1.1})
            if self.run("scrollY") == before:
                break
        if not self.gestures:
            self.notes.append("this page does not scroll, so nothing moves by itself: rehearse, then "
                              "film it with steps")
            self.stay(3.0)


# --------------------------------------------------------------------------
# Filming
# --------------------------------------------------------------------------

def local(url: str) -> bool:
    """Is it an app of this computer?"""
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        return (parts.scheme in ("http", "https") and (host in LOCAL or host.endswith(".localhost"))
                and not (parts.username or parts.password) and parts.port != 0)
    except ValueError:
        return False


@contextmanager
def _room() -> Iterator[Path]:
    folder = Path(tempfile.mkdtemp(prefix="democut-film-"))
    try:
        yield folder
    finally:
        shutil.rmtree(str(folder), ignore_errors=True)


def shoot(url: str, folder: Path, steps: Sequence[Dict[str, Any]] = (), view: str = "tall",
          rehearse: bool = False) -> Film:
    """``page.mp4`` and ``page.png`` in ``folder``. A rehearsal goes fast and records nothing."""
    ours = local(url)
    if not ours:
        webpage._check(url)
        if web_assets.offline():
            raise NotFilmed("DEMOCUT_OFFLINE is set: no page of the web is opened")
    if chrome.find() is None:
        raise NotFilmed("no browser was found to film with: install Chrome, Edge or Chromium, or "
                        "render one video first, which brings one")
    if len(steps) > MOST_STEPS:
        raise NotFilmed("%d steps at most" % MOST_STEPS)
    host = re.sub(r"^www\.", "", urlsplit(url).hostname or "")
    activity.stage(0.0, 0.15, "opening %s" % host)
    with webshot.way_out() as port, _room() as room, _Page(
            room, VIEWS[view], port, ours, rehearse) as page:
        page.ready()
        try:
            page.go(url)
            page.settle(OPENS)
            if page.run("location.protocol") not in ("https:", "http:"):
                raise NotFilmed("%s did not open%s" % (host, ": is the app running?" if ours else ""))
            if page.hands("refuse"):
                page.notes.append("a cookie notice was refused before filming")
                page.pause(0.8)
            if steps and steps[0]["do"] == "wait" and "target" in steps[0]:
                page.there(steps[0]["target"], OPENS)       # before the camera rolls
            if not rehearse:
                page.start()
            stage = "rehearsing" if rehearse else "filming"
            activity.stage(0.15, 0.8, "%s %s" % (stage, host))
            for number, step in enumerate(steps, 1):
                activity.within((number - 1) / float(len(steps)), "%s %s, step %d of %d"
                                % (stage, host, number, len(steps)))
                try:
                    page.indoors()
                    page.do(step)
                except NotFilmed as exc:
                    raise NotFilmed("step %d: %s" % (number, exc))
            if not steps:
                page.tour()
            end = 0.0 if rehearse else page.stop()
            if rehearse:                # what the last gesture led to is what comes next
                page.settle(webshot.LOADS)
            seen = page.run("[document.title.slice(0, 200), location.href.slice(0, 500)]")
            things = page.hands("list", LISTED)
            picture = page.shot(folder / "page.png")
        except (OSError, RuntimeError, ValueError) as exc:
            if isinstance(exc, RuntimeError) and type(exc) is not RuntimeError:
                raise                   # ours, or a cancellation
            raise NotFilmed("the browser stopped while filming %s: %s" % (host, exc))
        if page.refused:
            page.notes.append(
                "a public page is only read: what it wanted to send to %s was refused. That is often its "
                "statistics; a form, a sign-in or an account would not work there either" % ", ".join(sorted(page.refused)[:4]))
        if rehearse:
            return Film(None, 0.0, picture, page.gestures, things, seen[0], seen[1], page.notes)
        if not page.frames:
            raise NotFilmed("the browser drew nothing of %s" % host)
        activity.stage(0.8, 1.0, "writing the recording")
        video = folder / "page.mp4"
        page.develop(page.frames, end, video)
        return Film(video, end - page.frames[0][0], picture, page.gestures, things, seen[0],
                    seen[1], page.notes)
