"""DemoCut as an application: an icon to double-click, a window, nothing in a terminal.

    python -m democut app install       ~/Applications/DemoCut.app, a Start menu
                                        shortcut on Windows, a .desktop file on Linux
    python -m democut app uninstall     removes it, and nothing else
    python -m democut app open          what the icon does

The icon runs a launcher that lives a second: it starts the server in the background,
or finds the one already there, and opens the Studio in a window of its own. The
server ends by itself once its last window has been closed for a while, unless a
render is under way.

The application is made on the computer that uses it, from this folder, so there is
nothing to sign or to download. It points at this folder: moving it means installing
again, and the launcher says so.
"""

from __future__ import annotations

import json
import os
import plistlib
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Dict, List, Optional, Sequence

from democut import __version__
from democut import platform_support as plat
from democut.project import Store, _FileLock

NAME = "DemoCut"
IDENTIFIER = "local.democut.studio"
CODE = Path(__file__).resolve().parent.parent
PICTURES = Path(__file__).resolve().parent / "studio"
STATE, LOG, LOCK = ".app.json", ".app.log", ".app.lock"
GRACE = 20.0            # seconds without a window before the server goes
FIRST_WINDOW = 90.0     # a browser that has to start takes its time
STARTS_IN = 30.0
SYSTEM_PYTHON = "/usr/bin/python3"      # of macOS, once Apple's command line tools are there

# Browsers that can show one page as a window without tabs, the usual one first.
MAC_BROWSERS = ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium", "Vivaldi")
WINDOWS_BROWSERS = (
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe",
    r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe",
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe",
)
LINUX_BROWSERS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                  "microsoft-edge", "brave-browser")


# --------------------------------------------------------------------------
# The window
# --------------------------------------------------------------------------

def window_command(page: str, os_name: Optional[str] = None,
                   folders: Optional[Sequence[Path]] = None) -> Optional[List[str]]:
    """The command that shows ``page`` in a window of its own, or None: use a tab."""
    os_name = os_name or plat.current_os()
    if os_name == plat.MACOS:
        places = folders or (Path("/Applications"), Path.home() / "Applications")
        for browser in MAC_BROWSERS:
            for place in places:
                if (place / (browser + ".app")).is_dir():
                    # -n: a browser that is already open still gets the arguments.
                    return ["open", "-n", "-a", str(place / (browser + ".app")), "--args",
                            "--app=" + page]
        return ["open", "-a", "Safari", page]
    if os_name == plat.WINDOWS:
        for path in WINDOWS_BROWSERS:
            found = plat._expand(path)
            if found and Path(found).is_file():
                return [found, "--app=" + page]
        return None
    for name in LINUX_BROWSERS:
        found = shutil.which(name)
        if found:
            return [found, "--app=" + page]
    return None


def show(page: str) -> None:
    command = window_command(page)
    if command is None or not _runs(command):
        webbrowser.open(page)


def _runs(command: List[str]) -> bool:
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, shell=False, **_apart())
        if command[0] == "open":
            return child.wait(20) == 0
    except (OSError, subprocess.SubprocessError):
        return False
    return True


# --------------------------------------------------------------------------
# One server, whoever starts it
# --------------------------------------------------------------------------

def _ask(port: int, path: str, token: Optional[str] = None) -> Dict[str, Any]:
    request = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path),
                                     method="POST" if token else "GET")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    # Never through the proxy of the system: this is the computer talking to itself.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=5) as reply:
        return json.loads(reply.read().decode("utf-8"))


def running(root: Path) -> Optional[int]:
    """The port of the application's server, if one answers for these projects."""
    try:
        state = json.loads((root / STATE).read_text(encoding="utf-8"))
        port = int(state["port"])
        # An older DemoCut finishes what it does; it is not given a new window.
        told = _ask(port, "/api/health")
        if told.get("name") == "democut" and told.get("version") == __version__:
            return port
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


def _apart() -> Dict[str, Any]:
    """``Popen`` options for a child that outlives its parent and has no console."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200), "close_fds": True}
    return {"start_new_session": True}


def _start(root: Path) -> subprocess.Popen:
    environment = dict(os.environ, PYTHONIOENCODING="utf-8")
    with open(str(root / LOG), "wb") as log:
        return subprocess.Popen(
            [sys.executable, "-m", "democut", "app", "serve", "--projects", str(root)],
            cwd=str(CODE), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            shell=False, env=environment, **_apart())


class _LaunchLock(_FileLock):
    """Startup can take longer than a project JSON write."""

    STALE = STARTS_IN * 4
    PATIENCE = STARTS_IN * 2 + 5


def address(root: Path, start: Callable[[Path], Any] = _start) -> str:
    """The Studio's address, good for one window. Starts the server if there is none."""
    from democut.server import saved_token

    root.mkdir(parents=True, exist_ok=True)
    # Two double-clicks are one application.
    with _LaunchLock(root / LOCK):
        token = saved_token(root)
        port = running(root)
        if port is None:
            child = start(root)
            limit = time.monotonic() + STARTS_IN
            while port is None:
                if child.poll() is not None or time.monotonic() > limit:
                    raise RuntimeError("DemoCut did not start. " + _last_words(root))
                time.sleep(0.1)
                port = running(root)
    try:
        ticket = _ask(port, "/api/ticket", token)["ticket"]
    except (OSError, ValueError, KeyError) as exc:
        raise RuntimeError("DemoCut answers but refuses to open: %s" % exc)
    return "http://127.0.0.1:%d/#ticket=%s" % (port, ticket)


def _last_words(root: Path) -> str:
    try:
        lines = (root / LOG).read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        lines = []
    return lines[-1][:300] if lines else "Its log is %s" % (root / LOG)


def open_app(root=None, window: Callable[[str], None] = show) -> int:
    try:
        window(address(Store(root).root))
    except (RuntimeError, ValueError, OSError) as exc:
        _alert(str(exc))
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def _alert(message: str) -> None:
    """There is no terminal to read when an icon was clicked."""
    if sys.stderr is not None and sys.stderr.isatty():
        return
    if plat.current_os() == plat.MACOS:
        _runs(["osascript", "-e", "on run argv", "-e",
               'display alert "DemoCut" message (item 1 of argv) as critical', "-e", "end run",
               message])
    elif plat.current_os() == plat.WINDOWS:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, NAME, 0x10)
        except (ImportError, AttributeError, OSError):
            pass


def serve(root=None, port: Optional[int] = None, grace: float = GRACE,
          first: float = FIRST_WINDOW) -> int:
    """The server behind the icon: no address to copy, and it goes when it is not used."""
    from democut import server as web
    from democut.operations import App

    app = App(root)
    folder = app.store.root
    folder.mkdir(parents=True, exist_ok=True)
    server = None
    # The usual port first: a browser keeps its settings by address.
    for wanted in ((web.PORT, 0) if port is None else (port,)):
        try:
            server = web.Server(app, wanted)
            break
        except OSError as exc:
            problem = exc
    if server is None:
        raise RuntimeError("no port can be used (%s)" % problem)
    state = folder / STATE
    plat.write_text(state, json.dumps({"port": server.port, "pid": os.getpid(),
                                       "version": __version__}) + "\n")
    web.close_after(server, grace, first)
    print("DemoCut %s answers on port %d" % (__version__, server.port), flush=True)
    app.queue.keep()        # what the last session left undone
    try:
        server.serve_forever(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if json.loads(state.read_text(encoding="utf-8")).get("pid") == os.getpid():
                state.unlink()
        except (OSError, ValueError):
            pass
        server.mcp.close()
        server.server_close()
        app.close()
    print("The last window was closed: DemoCut stopped.", flush=True)
    return 0


# --------------------------------------------------------------------------
# macOS
# --------------------------------------------------------------------------

LAUNCHER = """#!/bin/sh
# Made by `python -m democut app install`. It opens the Studio of the folder below.
code=%(code)s
if [ ! -f "$code/democut/desktop.py" ]; then
    exec osascript -e 'display alert "DemoCut" message "Its folder has moved. In a terminal, go to the new one and run: python3 -m democut app install" as critical'
fi
# macOS asks once whether it may read Documents, Desktop or Downloads. A no is for good.
if ! ls "$code" >/dev/null 2>&1 || ! cd "$code"; then
    exec osascript -e 'display alert "DemoCut" message "macOS does not let it read its own folder. Open System Settings, Privacy & Security, Files and Folders, and allow DemoCut." as critical'
fi
for python in %(pythons)s; do
    if [ -x "$python" ] && "$python" -c "" 2>/dev/null; then
        exec "$python" -m democut app open%(more)s
    fi
done
exec osascript -e 'display alert "DemoCut" message "Python 3 is missing. In a terminal, run: xcode-select --install" as critical'
"""
# Every size a Dock, a Finder list and a Retina screen ask for.
ICON_SIZES = (16, 32, 128, 256, 512)


def default_folder(os_name: Optional[str] = None) -> Path:
    os_name = os_name or plat.current_os()
    if os_name == plat.MACOS:
        return Path.home() / "Applications"
    if os_name == plat.WINDOWS:
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "applications"


def guarded(folder: Path, home: Optional[Path] = None, os_name: Optional[str] = None) -> bool:
    """Whether macOS asks a person before an application may read ``folder``."""
    home = home or Path.home()
    return (os_name or plat.current_os()) == plat.MACOS and any(
        (home / name) in (folder, *folder.parents) for name in ("Documents", "Desktop", "Downloads"))


def info_plist() -> Dict[str, Any]:
    why = "Your DemoCut projects, recordings and screenshots may be in this folder."
    return {
        "CFBundleName": NAME, "CFBundleDisplayName": NAME, "CFBundleIdentifier": IDENTIFIER,
        "CFBundleExecutable": NAME, "CFBundleIconFile": NAME, "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": __version__, "CFBundleVersion": __version__,
        "CFBundleInfoDictionaryVersion": "6.0", "CFBundleDevelopmentRegion": "en",
        "LSMinimumSystemVersion": "11.0", "NSHighResolutionCapable": True,
        # The launcher is a script, which has no processor: without these two, a recent Mac
        # asks for Rosetta, or refuses with error -10669.
        "LSArchitecturePriority": ["arm64", "x86_64"], "LSRequiresNativeExecution": True,
        "LSApplicationCategoryType": "public.app-category.video",
        "NSDocumentsFolderUsageDescription": why, "NSDesktopFolderUsageDescription": why,
        "NSDownloadsFolderUsageDescription": why,
    }


def launcher_text(python: str, code: Path = CODE, projects: Optional[str] = None) -> str:
    pythons = [python] + ([SYSTEM_PYTHON] if python != SYSTEM_PYTHON else [])
    return LAUNCHER % {
        "code": shlex.quote(str(code)), "pythons": " ".join(shlex.quote(item) for item in pythons),
        "more": " --projects " + shlex.quote(projects) if projects else ""}


def make_icns(source: Path, target: Path) -> bool:
    """The logo in every size, with the two tools each Mac has."""
    with tempfile.TemporaryDirectory(prefix="democut-icon-") as room:
        folder = Path(room) / (NAME + ".iconset")
        folder.mkdir()
        try:
            for size in ICON_SIZES:
                for scale in (1, 2):
                    name = "icon_%dx%d%s.png" % (size, size, "@2x" if scale == 2 else "")
                    side = str(size * scale)
                    subprocess.run(["sips", "-z", side, side, str(source), "--out",
                                    str(folder / name)], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   check=True, shell=False, timeout=60)
            subprocess.run(["iconutil", "-c", "icns", str(folder), "-o", str(target)],
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=True, shell=False, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return False
    return target.is_file()


def _is_ours(bundle: Path) -> bool:
    try:
        with open(str(bundle / "Contents" / "Info.plist"), "rb") as stream:
            return plistlib.load(stream).get("CFBundleIdentifier") == IDENTIFIER
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False


def _install_mac(folder: Path, python: str, projects: Optional[str]) -> Path:
    bundle = folder / (NAME + ".app")
    if bundle.exists() and not _is_ours(bundle):
        raise RuntimeError("%s is another application: it stays as it is" % bundle)
    # Not in the folder itself: iCloud marks what it finds there, and codesign refuses the marks.
    room = Path(tempfile.mkdtemp(prefix="democut-app-"))
    try:
        made = room / (NAME + ".app")
        contents = made / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        (contents / "Resources").mkdir()
        with open(str(contents / "Info.plist"), "wb") as stream:
            plistlib.dump(info_plist(), stream)
        launcher = contents / "MacOS" / NAME
        plat.write_text(launcher, launcher_text(python, projects=projects))
        launcher.chmod(0o755)
        if not make_icns(PICTURES / "icon-mac.png", contents / "Resources" / (NAME + ".icns")):
            raise RuntimeError("DemoCut icon generation failed; the installed application was kept")
        # Signed by nobody: enough for macOS to remember what it was allowed to read.
        _runs_quietly(["codesign", "--force", "--sign", "-", str(made)])
        if bundle.exists():
            shutil.rmtree(str(bundle))
        shutil.move(str(made), str(bundle))
    finally:
        shutil.rmtree(str(room), ignore_errors=True)
    os.utime(str(bundle), None)         # the Finder looks at the icon again
    return bundle


def signed(bundle: Path) -> bool:
    """Does macOS know this application again? When it does not, it asks for access every time."""
    return _runs_quietly(["codesign", "--verify", str(bundle)])


def _runs_quietly(command: List[str]) -> bool:
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, shell=False, timeout=120).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# --------------------------------------------------------------------------
# Windows
# --------------------------------------------------------------------------

# The values travel in the environment: nothing to escape in the script.
SHORTCUT = ("$ErrorActionPreference='Stop';"
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:DEMOCUT_LNK);"
            "$s.TargetPath=$env:DEMOCUT_TARGET;$s.Arguments=$env:DEMOCUT_ARGUMENTS;"
            "$s.WorkingDirectory=$env:DEMOCUT_FOLDER;$s.IconLocation=$env:DEMOCUT_ICON;"
            "$s.Description='DemoCut Studio';$s.Save()")


def make_ico(source: Path, target: Path) -> Path:
    """An .ico is a small header in front of a PNG, since Windows Vista."""
    data = source.read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", width % 256, height % 256, 0, 0, 1, 32, len(data), 22)
    plat.write_bytes(target, header + entry + data)
    return target


def windowless(python: str) -> str:
    """``pythonw.exe`` next to ``python.exe``: no black window behind the Studio."""
    path = PureWindowsPath(python)
    quiet = str(path.with_name("pythonw.exe"))
    return quiet if path.name.lower() == "python.exe" and Path(quiet).is_file() else python


def _arguments(projects: Optional[str]) -> List[str]:
    return ["-m", "democut", "app", "open"] + (["--projects", projects] if projects else [])


def command_file(python: str, code: Path, projects: Optional[str]) -> str:
    """The launcher of last resort, for a Windows where PowerShell is forbidden."""
    values = [python, str(code)] + _arguments(projects)
    if any(any(sign in value for sign in ('"', "\r", "\n", "\0")) for value in values):
        raise ValueError("a Windows launcher path contains a quote or control character")

    def argument(value: str) -> str:
        # CMD metacharacters must be quoted even in paths without spaces. The CRT
        # consumes pairs of trailing backslashes before the closing double quote.
        trailing = len(value) - len(value.rstrip("\\"))
        return '"' + value.replace("%", "%%") + "\\" * trailing + '"'

    line = " ".join(argument(value) for value in [python] + _arguments(projects))
    return ('@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n'
            'cd /d "%s" || exit /b 1\r\n%s\r\n'
            % (str(code).replace("%", "%%"), line))


def _opens_democut(path: Path) -> bool:
    """A shortcut keeps its arguments as they were given, in UTF-16; a batch file quotes them."""
    held = path.read_bytes()
    return any(words in held for words in ("democut app open".encode("utf-16-le"),
                                           b"democut app open", b'"democut" "app" "open"'))


def _install_windows(folder: Path, python: str, projects: Optional[str]) -> Path:
    from democut import venvs

    python = windowless(python)
    icon = venvs.home() / (NAME + ".ico")
    icon.parent.mkdir(parents=True, exist_ok=True)
    make_ico(PICTURES / "icon-192.png", icon)
    link, script = folder / (NAME + ".lnk"), folder / (NAME + ".cmd")
    for path in (link, script):
        if path.is_file() and not _opens_democut(path):
            raise RuntimeError("%s is something else: it stays as it is" % path)
    environment = dict(
        os.environ, DEMOCUT_LNK=str(link), DEMOCUT_TARGET=python, DEMOCUT_FOLDER=str(CODE),
        DEMOCUT_ARGUMENTS=subprocess.list2cmdline(_arguments(projects)), DEMOCUT_ICON=str(icon))
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", SHORTCUT],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, env=environment, check=True, shell=False,
                       timeout=60)
    except (OSError, subprocess.SubprocessError):
        pass
    if link.is_file():
        if script.is_file():
            script.unlink()
        return link
    plat.write_bytes(script, command_file(python, CODE, projects).encode("utf-8"))
    return script


# --------------------------------------------------------------------------
# Linux
# --------------------------------------------------------------------------

def _desktop_value(value: str) -> str:
    """Escape a Desktop Entry string before it becomes a physical line."""
    return (value.replace("\\", "\\\\").replace("\n", "\\n")
            .replace("\r", "\\r").replace("\t", "\\t"))


def _desktop_quote(value: str) -> str:
    """One argument of an ``Exec`` line, by the rules of the Desktop Entry spec."""
    for sign in ("\\", '"', "`", "$"):
        value = value.replace(sign, "\\" + sign)
    # The whole file is unescaped once before the line is read.
    return '"%s"' % _desktop_value(value).replace("%", "%%")


def desktop_entry(python: str, code: Path, projects: Optional[str]) -> str:
    line = " ".join(_desktop_quote(item) for item in [python] + _arguments(projects))
    return ("[Desktop Entry]\nType=Application\nVersion=1.0\nName=%s\n"
            "Comment=Turn a real recording into a vertical demo video\n"
            "Comment[fr]=Une démo verticale à partir d'un vrai enregistrement\n"
            "Exec=%s\nPath=%s\nIcon=%s\nTerminal=false\nCategories=AudioVideo;Video;\n"
            "X-DemoCut=%s\n" % (NAME, line, _desktop_value(str(code)),
                                _desktop_value(str(code / "democut" / "studio" / "icon-512.png")),
                                IDENTIFIER))


def _install_linux(folder: Path, python: str, projects: Optional[str]) -> Path:
    path = folder / "democut.desktop"
    plat.write_text(path, desktop_entry(python, CODE, projects))
    path.chmod(0o755)
    return path


# --------------------------------------------------------------------------
# Both ways
# --------------------------------------------------------------------------

def _made(folder: Path, os_name: str) -> List[Path]:
    """What an installation leaves in ``folder``, and may therefore remove."""
    if os_name == plat.MACOS:
        return [path for path in [folder / (NAME + ".app")] if _is_ours(path)]
    if os_name == plat.WINDOWS:
        return [path for path in (folder / (NAME + ".lnk"), folder / (NAME + ".cmd"))
                if path.is_file() and _opens_democut(path)]
    path = folder / "democut.desktop"
    ours = path.is_file() and IDENTIFIER in path.read_text(encoding="utf-8", errors="replace")
    return [path] if ours else []


def install(folder=None, python: Optional[str] = None, projects: Optional[str] = None) -> Path:
    os_name = plat.current_os()
    folder = Path(folder).expanduser().resolve() if folder else default_folder()
    folder.mkdir(parents=True, exist_ok=True)
    python = python or sys.executable
    projects = str(Path(projects).expanduser().resolve()) if projects else None
    maker = {plat.MACOS: _install_mac, plat.WINDOWS: _install_windows}.get(
        os_name, _install_linux)
    return maker(folder, python, projects)


def uninstall(folder=None) -> List[Path]:
    folder = Path(folder).expanduser().resolve() if folder else default_folder()
    found = _made(folder, plat.current_os())
    for path in found:
        if path.is_dir():
            shutil.rmtree(str(path))
        else:
            path.unlink()
    return found
