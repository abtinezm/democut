"""Everything that differs between macOS, Windows and Linux, in one place.

The rest of the engine must not branch on ``sys.platform``: it asks this module
for a binary, a candidate directory or a text file helper. Keeping the OS
knowledge here is what makes the Windows support testable from a Mac -- the
lookup tables are data, and the tests drive them with a simulated OS.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

MACOS = "darwin"
WINDOWS = "win32"
LINUX = "linux"


def current_os() -> str:
    """``darwin`` / ``win32`` / ``linux``. Override with ``DEMOCUT_FAKE_OS`` in tests."""
    fake = os.environ.get("DEMOCUT_FAKE_OS")
    if fake:
        return fake
    if sys.platform.startswith("win"):
        return WINDOWS
    if sys.platform == "darwin":
        return MACOS
    return LINUX


def is_windows(os_name: Optional[str] = None) -> bool:
    return (os_name or current_os()) == WINDOWS


# --------------------------------------------------------------------------
# Binary discovery
# --------------------------------------------------------------------------

def executable_names(stem: str, os_name: Optional[str] = None) -> List[str]:
    """File names a binary can have, most specific first."""
    if is_windows(os_name):
        return [stem + ".exe", stem + ".com", stem]
    return [stem]


def script_names(stem: str, os_name: Optional[str] = None) -> List[str]:
    """File names a *launcher script* can have, most specific first.

    Node ships ``npx`` and ``npm`` as shell scripts with a ``.cmd`` shim on
    Windows; ``shutil.which("npx")`` there finds ``npx.cmd``, never a bare
    ``npx``. Python can start a ``.cmd`` from an argument list without a shell,
    so the only thing that has to change per OS is the name we look for.
    """
    if is_windows(os_name):
        return [stem + ".cmd", stem + ".exe", stem + ".bat", stem]
    return [stem]


# ``os.path.expandvars`` only understands %VAR% when it runs *on* Windows, so
# the Windows table is expanded by hand: same result on every OS, and testable
# from a Mac.
_WINDOWS_VAR_RE = re.compile(r"%([^%]+)%")
_MISSING = "\x00"


def _expand(template: str) -> Optional[str]:
    """Expand ~ and environment variables; None when a variable is undefined."""
    expanded = _WINDOWS_VAR_RE.sub(
        lambda match: os.environ.get(match.group(1), _MISSING), template
    )
    if _MISSING in expanded:
        return None
    return os.path.expandvars(os.path.expanduser(expanded))


# Homebrew keeps its complete FFmpeg off the PATH, and the one it puts there has no
# ``ass`` filter. Whoever installed the complete one wants it used.
BEFORE_PATH = {
    "ffmpeg": {MACOS: ["/opt/homebrew/opt/ffmpeg-full/bin", "/usr/local/opt/ffmpeg-full/bin"]},
}  # type: Dict[str, Dict[str, List[str]]]
BEFORE_PATH["ffprobe"] = BEFORE_PATH["ffmpeg"]

# Directories to try after PATH, per OS. Windows entries cover the three
# package managers people actually use (winget, Chocolatey, Scoop) plus the
# usual manual unzip spots.
FALLBACK_DIRS = {
    WINDOWS: [
        r"%LOCALAPPDATA%\Microsoft\WinGet\Links",
        r"%LOCALAPPDATA%\Microsoft\WindowsApps",
        r"%ProgramData%\chocolatey\bin",
        r"%USERPROFILE%\scoop\shims",
        r"%ProgramFiles%\ffmpeg\bin",
        r"%ProgramFiles(x86)%\ffmpeg\bin",
        r"C:\ffmpeg\bin",
    ],
    MACOS: [
        "~/.hermes/tools/ffmpeg-9.0.1-darwin-arm64",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/opt/local/bin",
    ],
    LINUX: [
        "/usr/bin",
        "/usr/local/bin",
        "/snap/bin",
        "~/.local/bin",
    ],
}


NODE_DIRS = {
    WINDOWS: [
        r"%ProgramFiles%\nodejs",
        r"%ProgramFiles(x86)%\nodejs",
        r"%LOCALAPPDATA%\Programs\nodejs",
        r"%APPDATA%\npm",
        r"%USERPROFILE%\scoop\shims",
        r"%ProgramData%\chocolatey\bin",
        r"%LOCALAPPDATA%\fnm_multishells",
        r"%USERPROFILE%\.volta\bin",
    ],
    MACOS: [
        "~/.hermes/node/bin",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "~/.volta/bin",
        "~/.nvm/versions/node",
    ],
    LINUX: [
        "/usr/bin",
        "/usr/local/bin",
        "~/.volta/bin",
        "~/.local/bin",
    ],
}


# The AI command lines of the user, when they have one. npm installs them as
# scripts, their own installers as programs.
AI_TOOLS = ("claude", "codex")
AI_DIRS = {
    WINDOWS: [
        r"%USERPROFILE%\.local\bin",
        r"%APPDATA%\npm",
        r"%LOCALAPPDATA%\Programs\claude",
        r"%LOCALAPPDATA%\Programs\codex",
        r"%LOCALAPPDATA%\Microsoft\WinGet\Links",
        r"%USERPROFILE%\scoop\shims",
        r"%USERPROFILE%\.volta\bin",
    ],
    MACOS: [
        "~/.local/bin",
        "~/.claude/local",
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "~/.volta/bin",
    ],
    LINUX: [
        "~/.local/bin",
        "~/.claude/local",
        "/usr/local/bin",
        "/usr/bin",
        "~/.volta/bin",
    ],
}


def _names_and_dirs(stem: str, os_name: str) -> Tuple[List[str], List[str]]:
    if stem in ("node", "npx", "npm"):
        return script_names(stem, os_name), NODE_DIRS.get(os_name, [])
    if stem in AI_TOOLS:
        # A real program first: a .cmd shim starts Node to do the same.
        names = executable_names(stem, os_name)
        return names[:1] + script_names(stem, os_name)[:1] if is_windows(
            os_name) else names, AI_DIRS.get(os_name, [])
    return executable_names(stem, os_name), FALLBACK_DIRS.get(os_name, [])


def candidate_paths(stem: str, os_name: Optional[str] = None) -> List[str]:
    """Every path worth trying for a binary, in order, without touching disk.

    Exposed (and unit-tested) so Windows discovery can be checked from a Mac.
    """
    os_name = os_name or current_os()
    names, directories = _names_and_dirs(stem, os_name)
    found = []  # type: List[str]
    for directory in directories:
        expanded = _expand(directory)
        if expanded is None:
            continue  # the variable is not set on this machine
        for name in names:
            found.append(str(PureWindowsPath(expanded, name))
                         if is_windows(os_name) else str(PurePath(expanded) / name))
    return found


def find_binary(
    stem: str,
    env_var: Optional[str] = None,
    os_name: Optional[str] = None,
) -> Optional[str]:
    """Locate an executable: explicit override, then PATH, then usual places."""
    if env_var:
        override = os.environ.get(env_var)
        if override:
            expanded = _expand(override)
            if expanded:
                path = Path(expanded)
                if path.is_file() and os.access(str(path), os.X_OK):
                    return str(path)
            return None  # an explicit override that is wrong must not fall back
    for directory in BEFORE_PATH.get(stem, {}).get(os_name or current_os(), []):
        path = os.path.join(directory, stem)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    for name in _names_and_dirs(stem, os_name or current_os())[0]:
        found = shutil.which(name)
        if found:
            return found
    for candidate in candidate_paths(stem, os_name):
        if Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


# --------------------------------------------------------------------------
# Text and atomic file helpers (Windows defaults to cp1252, so never implicit)
# --------------------------------------------------------------------------

def protect_inputs(inputs, out_dir) -> None:
    """Reject outputs containing inputs before any write or cleanup occurs."""
    root = Path(out_dir).resolve()
    for item in inputs:
        source = Path(item).resolve()
        if source == root or root in source.parents:
            from democut.render import RenderError
            raise RenderError("output directory contains an input source: %s" % source)
        # Also reject an existing output alias (hard link or symlink).
        for name in ("final.mp4", "cover.png", "captions.srt", "edit-plan.json",
                     "post.md", "post.json", "contact-sheet.jpg", "qa.json", "inspect.json",
                     "render-report.json"):
            target = root / name
            if target.exists() and source.exists() and target.samefile(source):
                from democut.render import RenderError
                raise RenderError("output aliases an input source: %s" % source)


def read_text(path) -> str:
    return Path(path).read_text(encoding="utf-8")


def own_group() -> Dict[str, Any]:
    """``Popen`` options that make a child, and its children, endable together."""
    return {} if os.name == "nt" else {"start_new_session": True}


def _descendants(pid: int) -> List[int]:
    """Every process below ``pid``, whatever group it moved to."""
    try:
        listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5,
                                shell=False, check=False).stdout.decode("ascii", "replace")
    except (OSError, subprocess.SubprocessError):
        return []
    children = {}       # type: Dict[int, List[int]]
    for line in listed.splitlines():
        pair = line.split()
        if len(pair) == 2 and pair[0].isdigit() and pair[1].isdigit():
            children.setdefault(int(pair[1]), []).append(int(pair[0]))
    found, left = [], [pid]     # type: Tuple[List[int], List[int]]
    while left:
        below = children.pop(left.pop(), [])
        found += below
        left += below
    return found


def end_process_tree(proc) -> None:
    """Stop a child started with :func:`own_group` and everything it started.

    ``npx`` starts Node, which starts a browser: ending the first one alone
    leaves the others rendering. The browser is given a group of its own, so
    the group of the first one is not enough either.
    """
    if os.name == "nt":  # pragma: no cover - exercised by CI on Windows
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, shell=False, check=False)
    else:
        below = _descendants(proc.pid)      # once their parent is gone, nothing links them
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        for pid in below:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    try:
        proc.kill()
    except OSError:
        pass
    proc.wait()


def folder_command(folder, os_name: Optional[str] = None) -> List[str]:
    """What shows a folder to the user. Windows has a function for it instead."""
    return ["open" if (os_name or current_os()) == MACOS else "xdg-open", str(folder)]


def open_folder(folder) -> None:
    if os.name == "nt":  # pragma: no cover - needs a Windows desktop
        os.startfile(str(folder))  # type: ignore[attr-defined]
        return
    argv = folder_command(folder)
    if not shutil.which(argv[0]):
        raise RuntimeError("no file manager was found: the folder is %s" % folder)
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, shell=False)


def beside(target: Path) -> Path:
    """A temporary name no other render writes to, even one of the same plan."""
    return target.with_name("%s.%d-%d.tmp" % (target.name, os.getpid(), threading.get_ident()))


def write_text(path, content: str, newline: str = "\n", bom: bool = False) -> None:
    """Atomic UTF-8 write: temp file in the same directory, then ``os.replace``."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = beside(target)
    encoding = "utf-8-sig" if bom else "utf-8"
    with open(str(tmp), "w", encoding=encoding, newline=newline) as handle:
        handle.write(content)
    os.replace(str(tmp), str(target))


def write_bytes(path, data: bytes) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = beside(target)
    with open(str(tmp), "wb") as handle:
        handle.write(data)
    os.replace(str(tmp), str(target))


def copy_into(source, directory) -> Path:
    destination = Path(directory) / Path(source).name
    Path(directory).mkdir(parents=True, exist_ok=True)
    shutil.copyfile(str(source), str(destination))
    return destination


def fresh_folder(path) -> Path:
    """An empty folder at ``path``, or beside it when what is there cannot be removed.

    A sync service (iCloud, OneDrive) or an antivirus can hold a file of the last
    render; that must cost a leftover folder, never the render.
    """
    wanted = Path(path)
    for number in range(1, 100):
        folder = wanted if number == 1 else wanted.with_name("%s-%d" % (wanted.name, number))
        shutil.rmtree(str(folder), ignore_errors=True)
        if not folder.exists():
            folder.mkdir(parents=True)
            return folder
    raise OSError("no work folder can be cleared at %s" % wanted)


def describe() -> Dict[str, object]:
    """Platform facts for ``doctor`` and ``qa.json``."""
    return {
        "os": current_os(),
        "sys_platform": sys.platform,
        "python": "%d.%d.%d" % sys.version_info[:3],
        "executable": sys.executable,
        "cwd": str(Path.cwd()),
        "filesystem_encoding": sys.getfilesystemencoding(),
    }


def unique(items: Iterable[str]) -> List[str]:
    seen = set()
    result = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result


def command_line(args: Sequence[str]) -> str:
    """Render an argument list for display only -- never fed back to a shell."""
    rendered = []
    for arg in args:
        if any(char in arg for char in ' \t"\''):
            rendered.append('"%s"' % arg.replace('"', '\\"'))
        else:
            rendered.append(arg)
    return " ".join(rendered)
