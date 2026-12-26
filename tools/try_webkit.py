#!/usr/bin/env python3
"""What a screenshot does not show, tried for real in WebKit, the engine of Safari. macOS only.

    python3 tools/try_webkit.py

Files and a folder let go from the Finder, a change made elsewhere that reaches the page, the
clipboard, the service worker. The tour already shows a video that plays. The clipboard is
given back as it was; when it holds something else than text, it is left alone.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from studio_tour import QUIET, ROOM, ROOT, Studio
from webkit import WebKit


def pasted() -> bytes:
    return subprocess.run(["pbpaste"], stdout=subprocess.PIPE).stdout


def elsewhere(url: str, name: str, given) -> None:
    root, token = url.split("/#token=")
    request = urllib.request.Request("%s/api/%s" % (root, name), json.dumps(given).encode("utf-8"), {
        "Authorization": "Bearer " + token, "Content-Type": "application/json"})
    urllib.request.urlopen(request, timeout=30).close()


def main() -> int:
    failed = []

    def check(name, fine, more="") -> None:
        print("%-4s %s%s" % ("ok" if fine else "FAIL", name, "  " + str(more) if more else ""), flush=True)
        if not fine:
            failed.append(name)

    shutil.rmtree(str(ROOM / "webkit-try"), ignore_errors=True)
    with tempfile.TemporaryDirectory() as room, Studio("webkit-try") as studio, WebKit(1440, 900) as page:
        folder = Path(room) / "Démo d'été"
        folder.mkdir()
        shutil.copy(str(ROOT / "README.md"), str(folder / "Présentation.md"))
        shutil.copy(str(ROOT / "democut" / "studio" / "show" / "app-capture.jpg"), str(folder / "écran.jpg"))
        page.go(studio.url)
        page.wait("document.querySelector('main.s-home, .home') !== null", 30)
        page.wait(QUIET, 30)

        page.drop([folder])
        page.wait("document.querySelectorAll('.track:not(.coming)').length === 2", 60)
        names = page.run("[...document.querySelectorAll('.track:not(.coming) .track-head')].map((one) => one.innerText).join(' ')")
        check("a folder dropped from the Finder", "écran.jpg" in names and "Présentation.md" in names)
        page.drop([ROOT / "examples" / "cli" / "cli-evidence.txt"])
        page.wait("document.querySelectorAll('.track:not(.coming)').length === 3", 60)
        check("a file dropped on a project", True)

        page.click("#write")
        page.wait("document.querySelector('main.s-story') !== null", 90)
        page.wait(QUIET, 90)
        check("the story is written", page.run("document.querySelectorAll('.card').length") > 2)

        # An AI client comments the same project: the page hears it from the server.
        elsewhere(studio.url, "add_comment", {"project": page.run("location.hash.split('/')[2]"),
                                              "text": "plus sec, dit ailleurs"})
        page.wait("document.body.innerText.includes('plus sec, dit ailleurs')", 15)
        check("a change made elsewhere shows by itself", True)

        page.run("location.hash = location.hash.replace(/[^/]*$/, 'voice')")
        page.wait("document.querySelector('main.s-voice') !== null", 20)
        page.wait(QUIET, 60)
        before = pasted()
        info = subprocess.run(["osascript", "-e", "clipboard info"], stdout=subprocess.PIPE).stdout
        nothing = all(int(size) <= 2 for size in re.findall(rb", (\d+)", info))      # a byte order mark
        if before or nothing:
            try:
                page.run("[...document.querySelectorAll('.btn')].find((one) => /Copier le texte|Copy the text/.test(one.innerText)).id = 'copy-it'")
                page.click("#copy-it")
                time.sleep(1)
                lines = page.run("[...document.querySelectorAll('.lines li')].map((one) => one.innerText)")
                got = pasted().decode("utf-8", "replace")
                check("a click copies the text, accents too", lines and all(line in got for line in lines))
            finally:
                subprocess.run(["pbcopy"], input=before)
        else:
            print("skip the clipboard: it holds something that is not text")

        page.run("(navigator.serviceWorker.ready.then((it) => { window.worker = it.active.scriptURL; }), true)")
        page.wait("window.worker !== undefined", 20)
        check("the service worker runs", page.run("window.worker").endswith("/sw.js"))
        check("the page complained about nothing", not page.said, " ".join(page.said))
    print("%d failed: %s" % (len(failed), ", ".join(failed)) if failed else "WebKit does it all.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
