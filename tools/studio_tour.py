#!/usr/bin/env python3
"""Drives the Studio like a person would, and photographs every screen and every state.

It starts the real server on a folder of its own under ``out/``, makes one project from
``examples/cli`` and one from a recording of the Studio itself, renders both, closes every door
there is, and leaves in ``exports/phase27/studio/`` a picture of each state in both languages at two
sizes, with what ``studio_audit.js`` measured at four widths. Each state is also read the way a
screen reader does (``studio_semantics.js``) and walked through with the Tab key alone. Nothing is
faked: every click goes through Chrome, or through WebKit, the engine of Safari.

    python3 tools/studio_tour.py                      # everything in Chrome, some minutes
    python3 tools/studio_tour.py --engine webkit      # the same in WebKit, on a Mac
    python3 tools/studio_tour.py doors                # one part, on what the others left

With axe-core unpacked in ``out/axe`` (``npm pack axe-core``), its rules are run as a second opinion.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence     # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from chrome import Chrome                               # noqa: E402
from democut import ffmpeg                              # noqa: E402

ROOM = ROOT / "out" / "studio-tour"
SHOTS = ROOT / "exports" / "phase27" / "studio"
AUDIT = (ROOT / "tools" / "studio_audit.js").read_text(encoding="utf-8")
SEMANTICS = (ROOT / "tools" / "studio_semantics.js").read_text(encoding="utf-8")
AXE = ROOT / "out" / "axe" / "package" / "axe.min.js"
# Where the keyboard is, whether one can see it, and what it should have met.
STOPS = """(() => {
  const root = document.querySelector('dialog[open]') || document.body;
  const shown = (node) => { const box = node.getBoundingClientRect(); return box.width && box.height
    && getComputedStyle(node).visibility !== 'hidden' && !node.closest('[hidden], .skip')
    && !(node.closest('details:not([open])') && !node.closest('summary')); };
  const groups = new Set();
  window.expected = [...root.querySelectorAll('a[href], button, input, select, textarea, summary, [tabindex="0"]')]
    .filter((node) => shown(node) && !node.disabled && node.tabIndex >= 0).filter((node) => {
      if (node.type !== 'radio') return true;
      if (groups.has(node.name)) return false;
      groups.add(node.name); return true; });
  window.met = []; window.radios = new Set();
  document.activeElement.blur();
  const start = document.createElement('i'); start.tabIndex = -1; root.prepend(start); start.focus(); start.remove();
  return window.expected.length; })()"""
STOP = """(() => {
  const at = document.activeElement;
  if (!at || at === document.body || at === document.documentElement) return {gone: true};
  const again = window.met.includes(at) && window.met[window.met.length - 1] !== at;
  const same = window.met[window.met.length - 1] === at;
  window.met.push(at);
  if (at.type === 'radio') window.radios.add(at.name);
  const what = `${at.tagName.toLowerCase()} "${(at.getAttribute('aria-label') || at.innerText || at.value || at.id || '').trim().slice(0, 40)}"`;
  if (again || same || at.matches('video, main')) return {again, same, what};
  const rings = [at, at.nextElementSibling, at.parentElement, at.parentElement && at.parentElement.parentElement].filter(Boolean);
  const ring = rings.some((node) => { const style = getComputedStyle(node);
    return style.outlineStyle !== 'none' && parseFloat(style.outlineWidth) > 0; })
    || at.matches('input:not([type=radio]):not([type=checkbox]):not([type=range]), textarea, select');
  const box = at.getBoundingClientRect();
  const [x, y] = [box.x + box.width / 2, box.y + Math.min(box.height / 2, 30)];
  const top = document.elementFromPoint(x, y);
  const away = box.bottom < 1 || box.top > innerHeight - 1 || box.right < 1 || box.left > innerWidth - 1;
  const covered = !away && top && !at.contains(top) && !top.contains(at) && !at.parentElement.contains(top);
  return {what, ring, away, covered: Boolean(covered)}; })()"""
# Read once the page has scrolled to it.
HIDDEN = """(() => { const at = document.activeElement, box = at.getBoundingClientRect();
  const top = document.elementFromPoint(box.x + box.width / 2, box.y + Math.min(box.height / 2, 30));
  return !top || !at.contains(top) && !top.contains(at) && !at.parentElement.contains(top); })()"""
# WebKit never gives the Tab key to a colour well: the field beside it is the way in.
MISSED = """window.expected.filter((node) => node.isConnected && !window.met.includes(node)
  && !(node.type === 'color' && !window.chrome && window.met.some((other) => other.matches('.hex')))
  && !(node.type === 'radio' && window.radios.has(node.name)))
  .map((node) => `${node.tagName.toLowerCase()} "${(node.getAttribute('aria-label') || node.innerText || node.id || '').trim().slice(0, 40)}"`)"""
SIZES = ((1440, 900), (1024, 768))
WIDTHS = ((1920, 1080), (1280, 800))      # measured, not photographed
COMMAND = 4 if sys.platform == "darwin" else 2      # the modifier, as Chrome counts them
QUIET = ("import('/app.js').then(({app}) => !app.boardBusy && !app.busy && !app.uploads.length "
         "&& [...document.images].every((item) => item.complete))")


class Studio(object):
    """The server, on its own folder of projects."""

    def __init__(self, room: str = "projects", **lacking: str):
        self.room, self.lacking = ROOM / room, lacking

    def __enter__(self) -> "Studio":
        self.room.mkdir(parents=True, exist_ok=True)
        self.process = subprocess.Popen(
            [sys.executable, "-u", "-m", "democut", "serve", "--port", "0", "--projects",
             str(self.room)], cwd=str(ROOT), env=dict(os.environ, **self.lacking), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
        for line in self.process.stdout:
            found = re.search(r"http://\S+#token=\S+", line)
            if found:
                self.url = found.group(0)
                return self
        raise RuntimeError("the Studio did not start")

    def __exit__(self, *_) -> None:
        self.process.terminate()
        self.process.wait()


class Tour(object):
    def __init__(self, page: Chrome, engine: str = "chrome", ask: bool = False):
        self.page, self.engine, self.ask = page, engine, ask
        self.shots = SHOTS / engine
        self.remarks = {}       # type: Dict[str, Dict[str, List[str]]]
        self.stops = {}         # type: Dict[str, List[str]]

    def quiet(self, seconds: float = 90) -> None:
        self.page.wait(QUIET, seconds)
        time.sleep(0.4)

    def speak(self, language: str) -> None:
        self.page.run("Promise.all([import('/i18n.js'), import('/app.js')]).then(([i, a]) => "
                      "{ if (i.language() !== '%s') { i.setLanguage('%s'); a.draw(); } })"
                      % (language, language))

    def heard(self) -> List[str]:
        """What a screen reader is told, by our rules, by axe-core's and by the browser's own tree."""
        said = list(self.page.run(SEMANTICS))
        if AXE.is_file():
            if not self.page.run("Boolean(window.axe)"):
                self.page.run("(() => { %s\n; return true; })()" % AXE.read_text(encoding="utf-8"))
            said += self.page.run(
                "axe.run(document.querySelector('dialog[open]') || document, {resultTypes: ['violations'],"
                " rules: {'color-contrast': {enabled: false}}}).then((told) => told.violations.flatMap("
                "(rule) => rule.nodes.slice(0, 4).map((node) => `axe ${rule.id}: ${node.target.join(' ')}`)))")
        if self.engine == "chrome":
            for node in self.page.send("Accessibility.getFullAXTree")["nodes"]:
                role = (node.get("role") or {}).get("value")
                if role in ("button", "link", "textbox", "checkbox", "radio", "combobox", "slider", "option",
                            "dialog", "listbox", "radiogroup", "image") and not node.get("ignored") \
                        and not (node.get("name") or {}).get("value", "").strip():
                    said.append("the browser itself finds no name: a %s, node %s" % (
                        role, node.get("backendDOMNodeId")))
        return said

    def walk(self) -> List[str]:
        """From the top to the end with the Tab key, as somebody without a mouse."""
        said, stops = [], []        # type: List[str], List[str]
        before = self.page.run("import('/app.js').then(({app}) => [app.scene || null, [...document.querySelectorAll("
                               "'[data-scroll]')].map((one) => [one.dataset.scroll, one.scrollTop, one.scrollLeft])])")
        count = self.page.run(STOPS)
        for _ in range(count + 60):
            self.page.key("Tab", "Tab", 9)
            at = self.page.run(STOP)
            for _ in range(5):      # the key travels to another process in WebKit
                if not at.get("same"):
                    break
                time.sleep(0.04)
                at = self.page.run(STOP)
            if at.get("gone") or at.get("again"):
                break
            stops.append(at["what"])
            if not at.get("ring", True):
                said.append("focused without a ring: " + at["what"])
            if at.get("covered") or at.get("away"):
                time.sleep(0.5)
                if not self.page.run(HIDDEN):
                    continue
                said.append("focused out of sight: " + at["what"])
        else:
            said.append("the Tab key never comes back")
        said += ["the Tab key misses " + one for one in self.page.run(MISSED)]
        self.stops[self.page.run("(document.querySelector('dialog[open]') || document.querySelector('main')).className"
                                 " + ' ' + location.hash.split('/').pop()")] = stops
        self.page.run("document.activeElement.blur()")
        self.page.run("import('/app.js').then(({pickScene}) => { const [scene, panes] = %s; scrollTo(0, 0);"
                      " if (scene) pickScene(scene); setTimeout(() => panes.forEach(([name, top, left]) => {"
                      " const one = document.querySelector(`[data-scroll=\"${name}\"]`);"
                      " if (one) one.scrollTo(left, top); }), 60); })" % json.dumps(before))
        time.sleep(0.2)
        return said

    def snap(self, name: str, settle: bool = True, languages: Sequence[str] = ("fr", "en"),
             at: str = "", again: Optional[Callable[[], None]] = None) -> None:
        """Both languages at both sizes, and the measures at the widths between and beyond.

        ``at`` is what the picture is about when it is not at the top of its pane, ``again``
        opens anew what does not follow a change of language, such as a dialog.
        """
        found = self.remarks.setdefault(name, {})
        self.page.rest()
        if settle:
            self.page.run("document.querySelector('dialog[open]') || document.activeElement.blur()")
            self.page.wait("document.querySelector('.toast') === null", 15)
        for language in languages:
            if len(languages) > 1:
                self.speak(language)
                if again:
                    again()
            for width, height in SIZES + (WIDTHS if settle else ()):
                self.page.resize(width, height)
                if settle:
                    self.quiet()
                else:
                    time.sleep(0.25)
                if at:
                    self.page.run("document.querySelector(%s).scrollIntoView({block: 'center'})" % json.dumps(at))
                    self.quiet()
                if (width, height) in SIZES:
                    self.page.shot(self.shots / ("%s-%s-%d.png" % (name, language, width)))
                if settle and width == SIZES[0][0]:
                    for remark in self.heard():
                        found.setdefault(remark, []).append("%s %d" % (language, width))
                for remark in self.page.run(AUDIT):
                    found.setdefault(remark, []).append("%s %d" % (language, width))
        self.page.resize(*SIZES[0])
        if len(languages) > 1:
            self.speak("fr")
        if settle:
            self.quiet()
            for remark in self.walk():
                found.setdefault(remark, []).append("Tab key")
        for remark, where in found.items():
            print("%-18s %s  [%s]" % (name, remark, ", ".join(where)), flush=True)

    def step(self, name: str) -> None:
        self.page.run("location.hash = location.hash.replace(/[^/]*$/, '%s')" % name)
        self.page.wait("document.querySelector('main.s-%s') !== null" % name, 20)
        self.quiet()

    def film(self, target: Path, actions, tail: float = 0.8) -> None:
        """Records the page while things happen in it, as a screen recorder would."""
        room = target.with_suffix("")
        shutil.rmtree(str(room), ignore_errors=True)
        room.mkdir(parents=True)
        frames = []
        began = time.monotonic()

        def roll(seconds: float) -> None:
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                at = time.monotonic() - began
                frames.append((at, self.page.shot(room / ("%05d.png" % len(frames)))))

        for act, seconds in actions:
            if act:
                act()
            roll(seconds)
        roll(tail)
        listing = ["ffconcat version 1.0"]
        for index, (at, picture) in enumerate(frames):
            after = frames[index + 1][0] if index + 1 < len(frames) else at + 0.1
            listing += ["file '%s'" % picture.name, "duration %.4f" % (after - at)]
        (room / "frames.txt").write_text("\n".join(listing) + "\n", encoding="utf-8")
        ffmpeg.ffmpeg(["-f", "concat", "-i", str(room / "frames.txt"), "-vf",
                       "fps=30,scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p", "-c:v", "libx264",
                       "-crf", "17", "-y", str(target)])
        shutil.rmtree(str(room))


def render(tour: Tour, name: str) -> None:
    page = tour.page
    page.key("Enter", "Enter", 13, COMMAND)
    page.wait("document.querySelector('.live') !== null", 30)
    page.wait("(document.querySelector('.percent') || {textContent: '99'}).textContent.replace('%','') >= 34", 400)
    tour.snap(name + "-live", settle=False)
    page.wait("document.querySelector('.result .post .acts, .problem') !== null", 900)
    time.sleep(0.45)
    page.shot(tour.shots / (name + "-done.png"))
    playing = page.run("(() => { const v = document.querySelector('.watch video');"
                       " return Boolean(v && !v.paused && v.currentTime > 0); })()")
    print("the finished video %s by itself" % ("plays" if playing else "DOES NOT PLAY"), flush=True)
    page.run("document.querySelector('.watch video').pause()")
    tour.quiet()


def home(tour: Tour, url: str) -> None:
    """A Studio nobody has used yet."""
    page = tour.page
    page.go(url)
    page.wait("document.querySelector('.home .three') !== null", 20)
    tour.snap("home-first")
    page.key("?", "Slash", 191)
    page.wait("document.querySelector('dialog .sheet-box') !== null", 5)
    tour.snap("shortcuts", languages=("fr",))
    page.key("Escape", "Escape", 27)
    page.run("location.hash = '#/setup'")
    page.wait("document.querySelector('.setup .parts') !== null", 20)
    tour.snap("setup")


def example(tour: Tour, url: str) -> None:
    """One click, and there is a whole project to look at."""
    page = tour.page
    page.go(url)
    page.click("[data-key=try]")
    page.wait("document.querySelectorAll('.track').length > 0", 60)
    tour.quiet()
    tour.snap("example-rushes")
    tour.step("story")
    page.click(".card:nth-child(2) .still")
    tour.snap("example-story")
    tour.step("style")
    tour.snap("example-style")
    page.click("[data-key=keep]")
    page.wait("document.querySelector('dialog .sheet-box') !== null", 5)
    tour.snap("keep-look", languages=("fr",))
    page.key("Escape", "Escape", 27)
    tour.step("render")
    tour.snap("example-render-before")


def cli(tour: Tour, url: str) -> None:
    """From the output of two commands to a video, without a recording."""
    page = tour.page
    page.go(url)
    page.wait("document.querySelector('.home') !== null", 20)
    page.files("#files", [ROOT / "examples" / "cli" / "cli-evidence.txt"])
    page.wait("document.querySelector('.track .strip.paper') !== null", 30)
    page.type(".bar .name", "DemoCut CLI")
    page.key("Enter", "Enter", 13)
    tour.snap("cli-rushes")
    page.click("#write")
    page.wait("document.querySelector('.cards') !== null", 60)
    tour.quiet()
    tour.snap("cli-story-first")
    page.click("#paste-open")
    page.type("#paste", (ROOT / "examples" / "cli" / "edit-plan.json").read_text(encoding="utf-8"))
    page.click("#import")
    page.wait("document.querySelectorAll('.card').length > 4", 60)
    tour.quiet()
    page.type("[data-key=nall]", "plus punchy")
    page.key("Enter", "Enter", 13)
    tour.quiet()
    page.type(".card .note-field input", "montre la commande en grand")
    page.key("Enter", "Enter", 13)
    tour.quiet()
    tour.snap("cli-story")
    tour.step("style")
    tour.snap("cli-looks")
    page.click("[data-key=lookblueprint]")
    tour.quiet()
    tour.snap("cli-blueprint")
    page.click("[data-key=looksalle-de-montage]")
    tour.quiet()
    page.click("[data-key=accentflash]")
    page.click("[data-key=basepaper]")
    tour.quiet()
    time.sleep(0.6)
    tour.quiet()
    tour.snap("cli-style")
    tour.step("voice")
    page.wait("document.querySelectorAll('.voices > ul .wave.flat').length === 0", 120)
    tour.snap("cli-voice")
    page.click(".voices .play")
    page.wait("[...document.querySelectorAll('.voice.playing .wave')].some((item) => item.style.getPropertyValue('--p') > 0.05)", 20)
    page.click(".voices .play")
    tour.step("rushes")
    tour.snap("cli-rushes-made")
    tour.step("render")
    tour.snap("cli-render-before")
    render(tour, "cli")
    tour.snap("cli-result")


def recorded(tour: Tour, target: Path) -> None:
    """Half a minute of somebody restyling the first project, filmed for the second one."""
    page = tour.page
    tour.film(target, [
        (None, 1.6),
        (lambda: page.click(".reel"), 2.6),
        (lambda: tour.step("story"), 1.4),
        (lambda: page.click(".card:nth-child(3) .still"), 2.2),
        (lambda: tour.step("style"), 2.0),
        (lambda: page.click("[data-key=lookneon-arcade]"), 3.6),
        (lambda: page.click("[data-key=lookclay-pop]"), 3.6),
        (lambda: page.click("[data-key=lookriso-zine]"), 3.4),
        (lambda: tour.step("voice"), 3.0),
        (lambda: tour.step("render"), 3.0)])


def app(tour: Tour, url: str) -> None:
    """From a screen recording, a screenshot and a README to a video."""
    page = tour.page
    page.go(url)
    page.wait("document.querySelector('.reel') !== null", 20)
    tour.quiet()
    take, still = ROOM / "studio.mp4", ROOM / "ecran-style.png"
    if not take.is_file():
        recorded(tour, take)
        page.go(url)
        page.wait("document.querySelector('.reel') !== null", 20)
    if not still.is_file():
        shutil.copyfile(str(tour.shots / "cli-style-fr-1440.png"), str(still))
    page.files("#files", [take, still, ROOT / "README.md"])
    page.wait("document.querySelectorAll('.track:not(.coming) .strip:not(.wait)').length === 3", 120)
    page.type(".bar .name", "Le Studio")
    page.key("Enter", "Enter", 13)
    tour.quiet()
    page.click(".chips .chip:nth-child(6)")
    page.click("[data-key=money]")
    tour.quiet()
    tour.snap("app-rushes")
    page.click("#write")
    page.wait("document.querySelector('.cards') !== null", 90)
    tour.quiet()
    if tour.ask:
        page.type("[data-key=goal]", "Des gens qui codent et n'ont jamais monté une vidéo. "
                                     "Ce qu'on retient : on change le style, on voit tout de suite.")
        page.click("#use-claude")
        page.click("#ask")
        time.sleep(6)
        tour.snap("app-asking", settle=False)
        page.wait("document.querySelector('.ai-busy') === null", 900)
        tour.quiet()
    # An AI that wrote the plan gave its own three.
    if page.run("document.querySelector('#hooks') !== null"):
        page.click("#hooks")
    page.wait("document.querySelectorAll('.hook').length > 3", 60)
    tour.quiet()
    tour.snap("app-story")
    tour.step("style")
    page.run("(() => { const e = document.querySelector('#colour'); e.value = '#e03131';"
             " e.dispatchEvent(new Event('input', {bubbles: true})); })()")
    page.wait("document.querySelector('.adjusted') !== null", 30)
    tour.quiet()
    page.click("[data-key=keep]")
    page.type("[data-key=lookname]", "Rouge maison")
    page.key("Enter", "Enter", 13)
    page.wait("document.querySelector('.kept .look') !== null", 20)
    tour.snap("app-style")
    page.key("k", "KeyK", 75, COMMAND)
    page.wait("document.querySelector('dialog.palette') !== null", 5)
    page.send("Input.insertText", text="sc")
    tour.snap("palette", languages=("fr",))
    page.key("Escape", "Escape", 27)
    render(tour, "app")
    page.click("#qa")
    page.wait("document.querySelector('.qa .score') !== null", 300)
    tour.snap("app-result")
    page.run("location.hash = '#/'")
    page.wait("document.querySelectorAll('.reel').length > 1", 20)
    tour.snap("home")


def looks(tour: Tour, url: str) -> None:
    """The gallery of looks: each one chosen with the mouse, kept by the server, and drawn."""
    page = tour.page
    page.go(url)
    page.wait("document.querySelector('.reel, [data-key=try]') !== null", 20)
    made = page.run("import('/api.js').then(({studio}) => studio('projects')).then((found) => "
                    "found.projects.filter((one) => one.scenes).map((one) => one.id))")
    page.run("location.hash = '#/p/%s/style'" % made[-1])
    page.wait("document.querySelector('main.s-style .gallery-row') !== null", 30)
    tour.quiet()
    slugs = page.run("[...document.querySelectorAll('input[name=look]')].map((item) => item.value)")
    print("%d looks in the gallery" % len(slugs), flush=True)
    for slug in slugs:
        page.click("input[name=look][value='%s']" % slug)
        page.wait("import('/api.js').then(({call}) => call('get_project', {project: '%s'}))"
                  ".then((one) => one.style.look === '%s')" % (made[-1], slug), 30)
        tour.quiet(180)
        wrong = page.run("import('/app.js').then(({app}) => app.boardError || (app.board ? '' : 'no board'))")
        if wrong:
            tour.remarks.setdefault("look-" + slug, {})["not drawn: %s" % wrong] = ["1440"]
        tour.snap("look-" + slug)


def around(tour: Tour) -> None:
    page = tour.page

    def call(name: str, given: Dict) -> Dict:
        return page.run("import('/api.js').then(({call}) => call(%s, %s))" % (json.dumps(name), json.dumps(given)))

    def tab(key: str) -> None:
        page.click("input[name=tabs][value=%s]" % key)
        tour.quiet()

    page.wait("document.querySelector('.reel') !== null", 20)
    film = next(one["id"] for one in page.run("import('/api.js').then(({studio}) => studio('projects'))")["projects"]
                if one["name"] == "DemoCut CLI")

    page.run("location.hash = '#/results'")
    page.wait("document.querySelector('main.s-results') !== null", 20)
    tour.snap("notebook-empty")

    page.run("location.hash = '#/p/%s/render'" % film)
    page.wait("document.querySelector('.result .post') !== null", 60)
    tour.quiet()
    tour.snap("post-kit")
    page.run("document.querySelector('.buffer').scrollIntoView({block: 'center'})")
    page.click("#buffer-start")
    page.wait("document.querySelector('#buffer-key') !== null", 20)
    tour.snap("buffer-no-key")
    page.click("#buffer-close")
    page.click("#posted")
    page.wait("document.querySelector('#unpost') !== null", 20)
    tour.snap("post-online")

    tab("client")
    tour.snap("client-tab")
    page.click("#pick-client")
    page.wait("document.querySelector('dialog #new-client') !== null", 10)
    tour.snap("client-list")
    page.click("#new-client")
    page.type("#client-name", "Atelier Nord")
    page.type("#client-link", "atelier-nord.example")
    tour.snap("client-form")
    page.click("#client-save")
    page.wait("document.querySelector('dialog[open] #new-client') !== null || !document.querySelector('dialog[open]')", 20)
    page.key("Escape", "Escape", 27)
    page.wait("document.querySelector('dialog[open]') === null", 10)
    page.click("#make-page")
    page.wait("document.querySelector('#page-save') !== null", 300)
    page.type("#answer", "Decision: changes requested\nLe titre de la deuxième scène est trop long.")
    page.click("#bring")
    tour.quiet()
    tour.snap("client-page")

    # Posted yesterday: its first figures are due.
    ago = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 26 * 3600))
    job = page.run("import('/app.js').then(({app}) => app.project.posted || [])")
    print("posted:", job, "moved to", ago, flush=True)
    call("mark_posted", {"project": film, "platform": job[0]["platform"], "at": ago})
    page.run("location.hash = '#/results'")
    page.wait("document.querySelector('ul.due') !== null", 20)
    tour.snap("notebook-due")
    page.type("ul.due input[required]", "1840")
    page.key("Enter", "Enter", 13)
    page.wait("document.querySelector('ul.due') === null", 20)
    tour.snap("notebook-noted")

    page.run("location.hash = '#/'")
    page.wait("document.querySelector('#new-series') !== null", 20)
    page.click("#new-series")
    page.type("#series-name", "Un outil par lundi")
    page.type("#series-titles", "Ripgrep\nLazygit\nZellij")
    page.click("input[name=monday]")
    tour.snap("series-form")
    page.click("#series-save")
    page.wait("document.querySelectorAll('.episodes li').length === 3", 30)
    tour.quiet()
    tour.snap("series")
    page.click("[data-key=radar]")
    page.wait("document.querySelector('.radar [data-key^=subject], .radar .stale') !== null", 120)
    tour.quiet()
    tour.snap("radar", at=".radar .subjects > li")

    page.run("location.hash = '#/p/%s/story'" % film)
    page.wait("document.querySelector('main.s-story .others') !== null", 30)
    tour.quiet()
    if page.run("document.querySelector('#hooks') !== null"):
        page.click("#hooks")
        page.wait("document.querySelectorAll('.hook').length > 1", 60)
        tour.quiet()
    page.click("#compare")
    page.wait("document.querySelector('dialog[open] .version') !== null", 30)
    page.key("Escape", "Escape", 27)

    def compare() -> None:
        if page.run("document.querySelector('dialog[open]') !== null"):
            page.key("Escape", "Escape", 27)
            page.wait("document.querySelector('dialog[open]') === null", 10)
        page.click("#compare")
        page.wait("document.querySelector('dialog[open] .version') !== null", 30)

    tour.snap("hooks-compare", again=compare)
    page.key("Escape", "Escape", 27)
    page.click("#translate-open")
    page.wait("document.querySelector('#tongue') !== null", 20)
    tour.snap("translate", at="#copy-translation")


def features(tour: Tour, _: str) -> None:
    """Around the video: posting it, a client, a series, the notebook, hooks, other versions."""
    shutil.rmtree(str(ROOM / "features"), ignore_errors=True)
    shutil.copytree(str(ROOM / "projects"), str(ROOM / "features"))
    with Studio("features") as studio:
        tour.page.go(studio.url)
        around(tour)


def doors(tour: Tour, _: str) -> None:
    """What there is to see when something is missing, empty, wrong, or not running."""
    page = tour.page
    nothing = str(ROOM / "nothing-here")
    for name in ("empty", "ffmpeg", "plain"):
        shutil.rmtree(str(ROOM / name), ignore_errors=True)
    with Studio("empty") as studio:
        page.go(studio.url)
        page.wait("document.querySelector('.home') !== null", 20)
        page.files("#files", [ROOT / "README.md"])
        page.wait("document.querySelector('.track .strip.paper') !== null", 30)
        page.click(".track-acts .icon-btn:last-child")
        page.wait("document.querySelector('.empty .gallery') !== null", 20)
        tour.snap("empty-rushes")
        for name in ("story", "style", "render"):
            page.run("location.hash = location.hash.replace(/[^/]*$/, '%s')" % name)
            page.wait("document.querySelector('main.s-%s') !== null" % name, 20)
            time.sleep(0.5)
            tour.snap("empty-" + name)
    page.wait("document.querySelector('.locked') !== null", 40)
    tour.snap("asleep", settle=False, languages=("fr",))
    with Studio("ffmpeg", DEMOCUT_FFMPEG=nothing) as studio:
        page.go(studio.url)
        page.wait("document.querySelector('.parts .needed') !== null", 20)
        tour.snap("no-ffmpeg")
    with Studio("plain", DEMOCUT_NODE=nothing, DEMOCUT_POCKET_PYTHON=nothing) as studio:
        page.go(studio.url)
        page.click("[data-key=try]")
        page.wait("document.querySelectorAll('.track').length > 0", 60)
        for name in ("story", "style", "voice", "render"):
            tour.step(name)
            tour.snap("plain-" + name)
        page.run("location.hash = '#/setup'")
        page.wait("document.querySelector('.setup .parts') !== null", 20)
        tour.snap("plain-setup")
        page.run("localStorage.clear()")
        page.go(studio.url.split("#")[0] + "?again")
        page.wait("document.querySelector('.locked') !== null", 20)
        tour.snap("locked", settle=False, languages=("fr",))


TOURS = {"home": home, "example": example, "cli": cli, "app": app, "looks": looks, "features": features,
         "doors": doors}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tours", nargs="*", choices=[[], *TOURS], help="which, all by default")
    parser.add_argument("--engine", choices=["chrome", "webkit"], default="chrome")
    parser.add_argument("--ask", action="store_true", help="lets Claude Code, if installed, "
                        "write the second story: it uses your own subscription")
    args = parser.parse_args()
    global ROOM
    ROOM = ROOM / args.engine       # the two engines can run at the same time
    names = args.tours or list(TOURS)
    if "home" in names:         # it needs a Studio nobody has used
        shutil.rmtree(str(ROOM / "projects"), ignore_errors=True)
    if args.engine == "webkit":
        from webkit import WebKit as Page
    else:
        Page = Chrome
    with Studio() as studio, Page(*SIZES[0]) as page:
        tour = Tour(page, args.engine, args.ask)
        try:
            for name in names:
                TOURS[name](tour, studio.url)
        except Exception:
            page.shot(tour.shots / "stopped.png")
            raise
        finally:
            print("\n".join(page.said) or "the pages complained about nothing")
            kept = tour.shots / "audit.json"
            before = json.loads(kept.read_text(encoding="utf-8")) if kept.is_file() else {}
            before.update(tour.remarks)
            order = tour.shots / "focus-order.json"
            known = json.loads(order.read_text(encoding="utf-8")) if order.is_file() else {}
            known.update(tour.stops)
            order.write_text(json.dumps(known, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            kept.write_text(json.dumps(before, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
