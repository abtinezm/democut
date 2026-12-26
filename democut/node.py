"""Finding Node and the bundled Remotion project, on every supported OS.

The motion engine shells out to ``npx remotion`` exactly once per render. All
the operating-system knowledge that needs -- where Node lives, that ``npx`` is
``npx.cmd`` on Windows, whether the project's ``node_modules`` were installed --
is here, so ``doctor`` can report it and the tests can simulate Windows from a
Mac.

Nothing in this module installs anything. If Remotion is missing, the engine
says so and the FFmpeg renderer stays available as ``--engine ffmpeg``.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

from democut import activity, ffmpeg
from democut import platform_support as plat

# The Remotion project that ships with DemoCut.
PROJECT_DIR = Path(__file__).resolve().parent.parent / "motion"

# The compositions a render asks for: the video, and its cover.
COMPOSITION_ID = "DemoCut"
COVER_ID = "Cover"
BOARD_ID = "StyleBoard"

# Remotion is free for individuals and for companies of up to three people;
# DemoCut never buys a licence and never creates an account. A company that
# does hold one passes its key through this variable.
LICENSE_KEY_ENV = "DEMOCUT_REMOTION_LICENSE_KEY"


class NodeUnavailable(RuntimeError):
    """Node, npx or the Remotion project is not usable on this machine."""


def find_node(os_name: Optional[str] = None) -> Optional[str]:
    return plat.find_binary("node", "DEMOCUT_NODE", os_name)


def find_npx(os_name: Optional[str] = None) -> Optional[str]:
    """Absolute path to ``npx`` (``npx.cmd`` on Windows), or None."""
    return plat.find_binary("npx", "DEMOCUT_NPX", os_name)


def project_dir() -> Path:
    """The Remotion project, overridable with ``DEMOCUT_MOTION_PROJECT``."""
    override = os.environ.get("DEMOCUT_MOTION_PROJECT")
    return Path(override).resolve() if override else PROJECT_DIR


def remotion_version(directory: Optional[Path] = None) -> Optional[str]:
    """The Remotion version the project pins, read from its package.json."""
    package = (directory or project_dir()) / "package.json"
    if not package.is_file():
        return None
    try:
        data = json.loads(package.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return (data.get("dependencies") or {}).get("remotion")


def installed(directory: Optional[Path] = None) -> bool:
    """True when ``npm install`` has already been run in the project."""
    directory = directory or project_dir()
    return (directory / "node_modules" / "remotion" / "package.json").is_file()


def license_key() -> Optional[str]:
    key = (os.environ.get(LICENSE_KEY_ENV) or "").strip()
    return key or None


def describe(os_name: Optional[str] = None) -> Dict:
    """Everything ``doctor`` reports about the motion engine's prerequisites."""
    directory = project_dir()
    node = find_node(os_name)
    npx = find_npx(os_name)
    report = {
        "project": str(directory),
        "project_present": (directory / "package.json").is_file(),
        "node": node,
        "npx": npx,
        "node_version": None,
        "remotion": remotion_version(directory),
        "node_modules": installed(directory),
        "searched": plat.candidate_paths("node", os_name),
        "license": "free licence (individual or company of up to 3 people); "
                   "set %s if your company holds a paid key" % LICENSE_KEY_ENV,
    }  # type: Dict
    if node:
        code, stdout, _ = ffmpeg.run([node, "--version"], check=False, timeout=60)
        if code == 0 and stdout.strip():
            report["node_version"] = stdout.strip().splitlines()[0]
    report["available"] = bool(
        node and npx and report["project_present"] and report["node_modules"]
    )
    report["reason"] = _reason(report)
    return report


def _reason(report: Dict) -> Optional[str]:
    if report["available"]:
        return None
    if not report["node"]:
        return "Node.js not found (install Node 18+ or set DEMOCUT_NODE)"
    if not report["npx"]:
        return "npx not found next to Node (set DEMOCUT_NPX)"
    if not report["project_present"]:
        return "the Remotion project is missing at %s" % report["project"]
    return "run `npm install` once in %s" % report["project"]


def available(os_name: Optional[str] = None) -> bool:
    return describe(os_name)["available"]


def remotion_command(args: List[str]) -> List[str]:
    """``npx remotion <args>``, with a licence key only when one is configured.

    An empty ``--license-key`` is not a valid key, so the flag is omitted
    rather than passed blank. DemoCut qualifies for Remotion's free licence and
    never buys one.
    """
    npx = find_npx()
    if not npx:
        raise NodeUnavailable(
            "npx not found. Install Node.js 18 or newer, or render with "
            "`--engine ffmpeg`. Looked on PATH and in: %s"
            % ", ".join(plat.candidate_paths("npx"))
        )
    command = [npx, "--no-install", "remotion"] + list(args)
    key = license_key()
    if key:
        command.append("--license-key=" + key)
    return command


def child_environment(node: Optional[str]) -> Optional[Dict[str, str]]:
    """The environment for ``npx``, with the Node that was found on its PATH.

    ``npx`` is a script that looks for ``node`` on PATH. An application started
    from the Dock or the Start menu does not have the terminal's PATH, so there
    ``npx`` is found, by its known location, and then fails to find Node.
    """
    if not node:
        return None
    folder = os.path.dirname(node)
    paths = os.environ.get("PATH", "").split(os.pathsep)
    if not folder or folder in paths:
        return None
    return dict(os.environ, PATH=os.pathsep.join([folder] + [path for path in paths if path]))


_FRAMES = re.compile(r"^Rendered (\d+)/(\d+)")
_BUNDLING = re.compile(r"^Bundling (\d+)%")


def _report_line(line: str) -> None:
    """Remotion's own counters, as progress inside the current stage."""
    frames = _FRAMES.match(line)
    if frames and int(frames.group(2)):
        done, total = int(frames.group(1)), int(frames.group(2))
        activity.within(0.1 + 0.9 * done / total, "frame %d of %d" % (done, total))
        return
    bundling = _BUNDLING.match(line)
    if bundling:
        activity.within(0.1 * int(bundling.group(1)) / 100.0, "preparing the renderer")


# What goes away by itself: a port two renders wanted, and a file iCloud or
# OneDrive was busy with when the project sits in a synced folder.
PASSING = ("Unknown system error -11", "EDEADLK", "EADDRINUSE", "EBUSY")
ATTEMPTS = 3


def run_remotion(args: List[str], timeout: int = 3600):
    """Run one ``npx remotion`` command from the project directory."""
    directory = project_dir()
    if not (directory / "package.json").is_file():
        raise NodeUnavailable("the Remotion project is missing at %s" % directory)
    if not installed(directory):
        raise NodeUnavailable(
            "the Remotion project has no node_modules: run `npm install` once "
            "in %s, or render with `--engine ffmpeg`" % directory
        )
    if activity.current():
        # Its counters are only printed at this level.
        args = ["--log=info" if arg == "--log=error" else arg for arg in args]
    command = remotion_command(args)
    for _ in range(ATTEMPTS):
        code, stdout, stderr = ffmpeg.run(command, cwd=directory, check=False, timeout=timeout,
                                          env=child_environment(find_node()),
                                          on_line=_report_line)
        if code == 0 or not any(sign in stderr + stdout for sign in PASSING):
            break
    if code != 0:
        raise NodeUnavailable(
            "%s failed (rc=%s):\n%s"
            % (plat.command_line(command[:4]), code,
               "\n".join((stderr or stdout).strip().splitlines()[-25:]))
        )
    return stdout, stderr
