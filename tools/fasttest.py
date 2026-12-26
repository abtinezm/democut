#!/usr/bin/env python3
"""Run the unittest suite in parallel, one subprocess per test module.

Same tests, same interpreter, same pass/fail semantics as
``python -m unittest discover -s tests``, just spread over CPU cores.

Usage:
    python3 tools/fasttest.py              # whole suite
    python3 tools/fasttest.py -k motion    # only modules whose name contains "motion"
    python3 tools/fasttest.py -j 4         # limit workers

Exit code is 0 only if every module passes. Standard library only (Python 3.9+).
"""
import argparse
import os
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUMMARY = re.compile(r"^Ran (\d+) tests? in ([\d.]+)s", re.M)
SKIPS = re.compile(r"skipped=(\d+)")


def modules(pattern):
    found = []
    for name in sorted(os.listdir(os.path.join(ROOT, "tests"))):
        if not (name.startswith("test") and name.endswith(".py")):
            continue
        if " " in name:  # iCloud conflict copies like "test_x 2.py"
            continue
        mod = "tests." + name[:-3]
        if pattern and pattern not in mod:
            continue
        found.append(mod)
    return found


def iter_cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            for case in iter_cases(item):
                yield case
        else:
            yield item


def shards(mods):
    """Split modules into TestCase classes so one slow module can't serialize the run."""
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    loader = unittest.TestLoader()
    out = []
    for mod in mods:
        try:
            suite = loader.loadTestsFromName(mod)
        except Exception:  # import error: let the subprocess report it
            out.append(mod)
            continue
        classes = []
        for case in iter_cases(suite):
            cls = type(case)
            if cls.__module__ != mod or cls.__name__.startswith("_"):
                classes = None  # loader/failed-import placeholders: run module whole
                break
            name = mod + "." + cls.__name__
            if name not in classes:
                classes.append(name)
        out.extend(classes or [mod])
    return out


def run(mod):
    start = time.time()
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", mod],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        universal_newlines=True,
    )
    return mod, proc.returncode, proc.stdout, time.time() - start


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-k", default="", help="substring filter on module name")
    ap.add_argument("-j", type=int, default=os.cpu_count() or 4, help="workers")
    ap.add_argument("-v", action="store_true", help="print output of passing modules too")
    args = ap.parse_args()

    mods = modules(args.k)
    if not mods:
        print("no test modules matched", file=sys.stderr)
        return 2
    t0 = time.time()
    jobs = shards(mods)
    total = skipped = 0
    failed = []
    timings = []
    with ThreadPoolExecutor(max_workers=max(1, args.j)) as pool:
        futures = [pool.submit(run, m) for m in jobs]
        for fut in as_completed(futures):
            mod, code, out, secs = fut.result()
            timings.append((secs, mod))
            m = SUMMARY.search(out)
            total += int(m.group(1)) if m else 0
            s = SKIPS.search(out.splitlines()[-1] if out.strip() else "")
            skipped += int(s.group(1)) if s else 0
            if code != 0 or not m:
                failed.append(mod)
                print("=" * 70 + "\nFAIL " + mod + "\n" + out)
            elif args.v:
                print(out)
    wall = time.time() - t0
    slow = ", ".join("%s %.0fs" % (mod.split(".")[-1], secs) for secs, mod in sorted(timings, reverse=True)[:3])
    print("Ran %d tests in %d modules, %.1fs wall (%s) on %s, skipped=%d" % (
        total, len(mods), wall, slow, sys.version.split()[0], skipped))
    if failed:
        print("FAILED modules: " + ", ".join(sorted(failed)))
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
