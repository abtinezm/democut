"""What this computer still lacks to make a video, and the one command that brings it.

``doctor`` proves that everything works and takes seconds. This answers the
Studio's first question in a fraction of one: is FFmpeg there, will the motion
engine run, can a voice speak -- and, when not, exactly what to paste in a
terminal on *this* system.

DemoCut installs one thing by itself, and only when asked: a voice, in its own
virtual environment (:mod:`democut.venvs`). FFmpeg and Node belong to the user's
system, so their command is shown and never run.
"""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from democut import activity, ffmpeg, jobs, neural, node, redact, venvs
from democut import platform_support as plat

# What the renderers cannot do without. ``ass`` draws the words of the FFmpeg engine:
# Homebrew's plain ``ffmpeg`` is built without it, its ``ffmpeg-full`` with it.
NEEDED = ("libx264", "aac", "ass", "loudnorm", "overlay", "scale")
HOMEBREW = '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
LINUX_INSTALLERS = (("apt-get", "sudo apt-get install -y %s"), ("dnf", "sudo dnf install -y %s"),
                    ("pacman", "sudo pacman -S --needed %s"), ("zypper", "sudo zypper install %s"))
PACKAGES = {
    "ffmpeg": {plat.MACOS: "ffmpeg-full", plat.WINDOWS: "Gyan.FFmpeg", plat.LINUX: "ffmpeg"},
    "node": {plat.MACOS: "node", plat.WINDOWS: "OpenJS.NodeJS.LTS", plat.LINUX: "nodejs npm"},
    "python": {plat.MACOS: "python@3.12", plat.WINDOWS: "Python.Python.3.12",
               plat.LINUX: "python3-venv"},
}
VOICE = "pocket"


def _brew() -> Optional[str]:
    return plat.find_binary("brew", None, plat.MACOS)


def install_command(what: str, os_name: Optional[str] = None,
                    machine: Optional[str] = None) -> str:
    """The line that installs a system package, for the package manager people have."""
    os_name = os_name or plat.current_os()
    package = PACKAGES[what][os_name]
    if os_name == plat.WINDOWS:
        return "winget install --exact --id " + package
    if os_name == plat.LINUX:
        for tool, line in LINUX_INSTALLERS:
            if shutil.which(tool):
                return line % package
        return LINUX_INSTALLERS[0][1] % package
    if _brew():
        return "brew install " + package
    # A Mac fresh out of its box: Homebrew first, in the same line. It is not on
    # the PATH of the terminal that has just installed it.
    folder = "/opt/homebrew" if (machine or platform.machine()) == "arm64" else "/usr/local"
    return "%s && %s/bin/brew install %s" % (HOMEBREW, folder, package)


def modules_command(folder: Path, os_name: Optional[str] = None) -> str:
    """``npm install`` where the motion engine is, whatever the terminal's folder."""
    if plat.is_windows(os_name):
        return 'npm install --prefix "%s"' % folder
    told = shlex.quote(str(folder))
    home = str(Path.home())
    if told.startswith(home + "/"):     # only when nothing needed quotes, which would stop the ~
        told = "~" + told[len(home):]
    return "npm install --prefix " + told


def _ffmpeg(os_name: Optional[str]) -> Dict[str, Any]:
    binary = ffmpeg.find_ffmpeg()
    able = ffmpeg.capabilities() if binary else {}
    missing = [name for name in NEEDED if not able.get(name)]
    state = "ready" if binary and not missing else "partial" if binary else "missing"
    return {"state": state, "path": redact.paths(binary) if binary else None,
            "lacks": missing if binary else [],
            "command": None if state == "ready" else install_command("ffmpeg", os_name)}


def _motion(os_name: Optional[str]) -> Dict[str, Any]:
    seen = node.describe()
    command = None
    if not seen["available"]:
        command = modules_command(node.project_dir(), os_name)
        if not (seen["node"] and seen["npx"]):
            command = "%s && %s" % (install_command("node", os_name), command)
    return {"state": "ready" if seen["available"] else "missing",
            "reason": redact.text(seen["reason"] or "") or None, "command": command}


def _voice(os_name: Optional[str]) -> Dict[str, Any]:
    if venvs.python_for(VOICE):
        return {"state": "ready", "installable": False, "command": None}
    # Looking for the Pythons is enough here; the installer starts them to be sure.
    able = bool(venvs.python_candidates(VOICE))
    return {"state": "missing", "installable": able,
            "command": None if able else install_command("python", os_name)}


def look(os_name: Optional[str] = None) -> Dict[str, Any]:
    """Three answers, in the order they matter. Only FFmpeg is indispensable."""
    found = {"ffmpeg": _ffmpeg(os_name), "motion": _motion(os_name), "voice": _voice(os_name)}
    return dict(found, os=os_name or plat.current_os(),
                ready=found["ffmpeg"]["state"] == "ready")


# --------------------------------------------------------------------------
# Installing the voice
# --------------------------------------------------------------------------

def _weight(folder: Path) -> int:
    """The bytes under a folder: what pip has written so far."""
    total = 0
    for root, _, files in os.walk(str(folder)):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                continue        # pip moves its files while they are counted
    return total


class Installer(object):
    """One installation at a time, in the background, for a page that may be closed.

    There is no percentage: pip does not tell what is left. What can be measured is
    said instead: the step, the seconds and the megabytes that are really on the disk.
    """

    STEPS = ("python", "packages", "model")
    LOOK_EVERY = 1.5

    def __init__(self, install: Callable = venvs.install, warm_up: Callable = neural.warm_up,
                 changed: Optional[Callable[[], None]] = None):
        self._install, self._warm_up = install, warm_up
        self._changed = changed or (lambda: None)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None     # type: Optional[threading.Thread]
        self._began = 0.0
        self._state = {"state": "idle", "step": None, "bytes": 0, "error": None
                       }        # type: Dict[str, Any]

    def view(self) -> Dict[str, Any]:
        with self._lock:
            seen = dict(self._state)
        seen["seconds"] = round(time.monotonic() - self._began) if self.busy() else 0
        return seen

    def busy(self) -> bool:
        with self._lock:
            return self._state["state"] == "running"

    def _set(self, **values: Any) -> None:
        with self._lock:
            self._state.update(values)
        self._changed()

    def start(self, name: str = VOICE, language: str = "fr") -> Dict[str, Any]:
        with self._lock:
            if self._state["state"] != "running":
                self._stop.clear()
                self._began = time.monotonic()
                self._state = {"state": "running", "step": self.STEPS[0], "bytes": 0,
                               "error": None}
                self._thread = threading.Thread(target=self._run, args=(name, language),
                                                name="democut-install", daemon=True)
                self._thread.start()
        return self.view()

    def cancel(self) -> Dict[str, Any]:
        self._stop.set()
        thread = self._thread
        if thread:
            thread.join(10)
        return self.view()

    def _measure(self, folder: Path, over: threading.Event) -> None:
        while not over.wait(self.LOOK_EVERY):
            self._set(bytes=_weight(folder))

    def _run(self, name: str, language: str) -> None:
        folder, over = venvs.venv_dir(name), threading.Event()
        threading.Thread(target=self._measure, args=(folder, over), daemon=True).start()

        def say(line: str) -> None:
            if line.startswith("installing"):
                self._set(step=self.STEPS[1])

        try:
            with activity.watching(activity.Activity(None, self._stop.is_set)):
                self._install(name, say)
                self._set(step=self.STEPS[2])
                with tempfile.TemporaryDirectory(prefix="democut-install-") as room:
                    self._warm_up(name, room, language)
            self._set(state="done", step=None)
        except activity.Cancelled:
            self._set(state="cancelled", step=None)
        except Exception as exc:        # said on the page, whatever it was
            self._set(state="failed", step=None, error=jobs.explain(exc))
        finally:
            over.set()
