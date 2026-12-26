#!/usr/bin/env python3
"""Render the examples in every look and in its variant, and count the QA results.

    python3 tools/render_looks.py exports/phase27 [--example cli] [--engine ffmpeg]
                                  [--only riso-zine] [--no-variants] [--jobs 2] [--again]

Writes ``<example>/<slug>/`` and ``<example>/<slug>-variant/`` under the folder,
and the log of each render in ``logs/``. A video that already passed QA is kept,
so an interrupted run goes on where it stopped; ``--again`` renders it anew.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from democut import looks  # noqa: E402

SAY = threading.Lock()


def verdict(folder: Path) -> str:
    """``15 pass``, or the checks that did not pass; empty without a finished render."""
    try:
        report = json.loads((folder / "qa.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    wrong = ["%s %s" % (check["check"], check["status"]) for check in report["checks"]
             if check["status"] != "pass"]
    return ", ".join(wrong) or "%d pass" % len(report["checks"])


def render(source: Path, example: str, slug: str, variant: bool, options) -> Tuple[str, str]:
    name = slug + ("-variant" if variant else "")
    folder = source / example / name
    if not options.again and verdict(folder).endswith(" pass"):
        return "%s/%s" % (example, name), verdict(folder) + " (kept)"
    if (folder / "qa.json").exists():
        (folder / "qa.json").unlink()
    command = [sys.executable, "-m", "democut", "render",
               "examples/%s/edit-plan.json" % example, "--look", slug, "--out", str(folder)]
    if options.engine:
        command += ["--engine", options.engine]
    if variant:
        for pair in looks.load(slug)["variant"]["set"].items():
            command += ["--set", "%s=%s" % pair]
    log = source / "logs" / ("%s-%s.log" % (example, name))
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(str(log), "wb") as out:
        code = subprocess.call(command, cwd=str(ROOT), stdout=out, stderr=subprocess.STDOUT)
    found = verdict(folder) or "no QA report, exit %d, see %s" % (code, log)
    with SAY:
        print("%-34s %s" % (example + "/" + name, found), flush=True)
    return "%s/%s" % (example, name), found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder")
    parser.add_argument("--example", action="append", choices=("cli", "app-capture"))
    parser.add_argument("--engine", choices=("motion", "ffmpeg"))
    parser.add_argument("--only", action="append", help="a look; repeatable")
    parser.add_argument("--no-variants", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--again", action="store_true")
    options = parser.parse_args()
    source = Path(options.folder).resolve()
    slugs = options.only or [slug for slug in looks.available() if slug != looks.HOUSE]
    wanted = [(example, slug, variant)
              for example in options.example or ("cli", "app-capture")
              for slug in slugs
              for variant in ((False,) if options.no_variants else (False, True))]
    with ThreadPoolExecutor(max_workers=options.jobs) as pool:
        results = list(pool.map(lambda job: render(source, *job, options=options), wanted))
    wrong = [result for result in results if " pass" not in result[1]]  # type: List[Tuple[str, str]]
    print("%d videos, %d with every QA check passed" % (len(results), len(results) - len(wrong)))
    for name, found in wrong:
        print("  %s: %s" % (name, found))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
