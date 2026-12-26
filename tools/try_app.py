#!/usr/bin/env python3
"""Make DemoCut.app in a temporary folder, double-click it, and see that it lives and dies well.

    python3 tools/try_app.py [--copy] [--keep]

macOS only. What a user does, with nothing of theirs touched: the application and its
projects are in a folder that is thrown away. It opens a real window for a few seconds.

macOS asks a person before an application may read Documents, Desktop or Downloads. When
DemoCut is in one of them and nobody has said yes, ``--copy`` tries the application from a
copy of the code in the temporary folder instead. It says nothing about that permission.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import desktop  # noqa: E402

# The windows on screen and who they belong to. Asks for no permission: the titles stay private.
WINDOWS = """ObjC.import('CoreGraphics');
JSON.stringify(ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(1, 0)))
  .filter((one) => one.kCGWindowLayer === 0 && one.kCGWindowBounds.Height > 200)
  .map((one) => [one.kCGWindowNumber, one.kCGWindowOwnerName, one.kCGWindowBounds.Width,
                 one.kCGWindowBounds.Height]))"""
CLOSE = """on run argv
tell application "Google Chrome" to close (every window whose URL of active tab contains (item 1 of argv))
end run"""


def ran(command: List[str], seconds: float = 30, folder: Path = ROOT) -> str:
    return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=seconds,
                          cwd=str(folder), stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace").stdout.strip()


def windows() -> List[Any]:
    return json.loads(ran(["osascript", "-l", "JavaScript", "-e", WINDOWS]))


def until(true: Callable[[], Any], seconds: float) -> Any:
    limit = time.monotonic() + seconds
    while time.monotonic() < limit:
        found = true()
        if found:
            return found
        time.sleep(0.25)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="leave the application there")
    parser.add_argument("--copy", action="store_true", help="try it from a copy of the code")
    options = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("this one is for a Mac")
    room = Path(tempfile.mkdtemp(prefix="democut-try-"))
    projects = room / "Mes projets d'été"
    code = ROOT
    if options.copy:
        code = room / "democut"
        shutil.copytree(str(ROOT / "democut"), str(code / "democut"),
                        ignore=shutil.ignore_patterns("__pycache__"))
    print("The code is in %s" % code)
    failed = []

    def check(name: str, fine: Any, more: str = "") -> None:
        print("%-4s %s%s" % ("ok" if fine else "FAIL", name, "  " + more if more else ""), flush=True)
        if not fine:
            failed.append(name)

    try:
        print(ran([sys.executable, "-m", "democut", "app", "install", "--folder", str(room),
                   "--projects", str(projects)], 120, code))
        bundle = room / "DemoCut.app"
        with open(str(bundle / "Contents" / "Info.plist"), "rb") as stream:
            check("its property list is read back", plistlib.load(stream)["CFBundleName"] == "DemoCut")
        check("it has an icon", (bundle / "Contents" / "Resources" / "DemoCut.icns").is_file())
        check("its signature holds", not ran(["codesign", "--verify", "--strict", str(bundle)]))

        before = {one[0] for one in windows()}
        began = time.monotonic()
        said = ran(["open", str(bundle)])
        check("macOS opens it", not said, said)
        port = until(lambda: desktop.running(projects), 60)
        check("the server answers", port, "port %s after %.1f s" % (port, time.monotonic() - began))
        if not port:
            print("If an alert speaks of Files and Folders, macOS keeps the application out of "
                  "this folder: allow it there, or use --copy.")
            return 1
        pid = json.loads((projects / desktop.STATE).read_text(encoding="utf-8"))["pid"]
        seen = until(lambda: [one for one in windows() if one[0] not in before], 20)
        check("a window opens", seen, "%s %dx%d after %.1f s" % (
            tuple(seen[0][1:]) + (time.monotonic() - began,)) if seen else "")
        with urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=5) as page:
            check("the Studio is served", b"DemoCut" in page.read())

        def followed() -> str:
            return ran(["lsof", "-nP", "-a", "-iTCP:%d" % port, "-sTCP:ESTABLISHED", "-p", str(pid)])
        check("the window follows the server", until(followed, 20))

        ran(["open", str(bundle)])
        time.sleep(4)
        again = json.loads((projects / desktop.STATE).read_text(encoding="utf-8"))
        check("a second double-click finds the same server", again == {
            "port": port, "pid": pid, "version": again["version"]})

        closing = time.monotonic()
        said = ran(["osascript", "-e", CLOSE, "127.0.0.1:%d" % port], 30)
        check("its windows close", "error" not in said.lower(), said)
        gone = until(lambda: desktop.running(projects) is None, desktop.GRACE + 20)
        check("the server ends by itself", gone, "%.0f s after the last window" % (time.monotonic() - closing))
        check("it leaves no state behind", not (projects / desktop.STATE).exists())
        if not options.keep:
            print(ran([sys.executable, "-m", "democut", "app", "uninstall", "--folder", str(room)]))
            check("it is removed", not bundle.exists())
    finally:
        if not options.keep:
            shutil.rmtree(str(room), ignore_errors=True)
    print("%d failed: %s" % (len(failed), ", ".join(failed)) if failed else "The application works.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
