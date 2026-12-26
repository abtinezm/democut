"""The renders to do one after another, whatever happens to the program meanwhile.

``~/DemoCut/.queue`` lists them, with the job each one became. A render that was
cut short -- the computer slept for good, the Studio was closed, the process was
killed -- is started again from there: when the Studio opens, or when an AI client
asks for the queue. A render somebody cancelled, or that failed, is not.

Several processes may look after the same file. Each entry is claimed under a
lock, so an interrupted render is taken over once.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from democut import jobs as jobs_module
from democut import platform_support as plat
from democut import redact
from democut.jobs import ACTIVE, DONE, FAILED, INTERRUPTED, QUEUED, Jobs
from democut.plan import PlanError
from democut.project import ProjectError, Store, _FileLock, now

FILE, LOCK = ".queue", ".queue-lock"
ROUND = 15.0            # seconds between two looks at the file, when a server keeps it
TRIES = 3               # a render that kills the program is not started for ever


class Queue(object):
    def __init__(self, store: Store, jobs: Jobs):
        self.store = store
        self.jobs = jobs
        self._silent = set()    # type: set     # jobs that seemed dead the last time
        self._stop = threading.Event()
        self._keeper = None     # type: Optional[threading.Thread]

    # -- the file --------------------------------------------------------------
    @property
    def path(self) -> Path:
        return self.store.root / FILE

    def _read(self) -> List[Dict[str, Any]]:
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))["entries"]
        except (OSError, ValueError, KeyError, TypeError):
            return []
        return [entry for entry in entries if isinstance(entry, dict) and entry.get("project")]

    def _write(self, entries: List[Dict[str, Any]]) -> None:
        plat.write_text(self.path, json.dumps({"entries": entries}, indent=2) + "\n")

    def _lock(self) -> _FileLock:
        self.store.root.mkdir(parents=True, exist_ok=True)
        return _FileLock(self.store.root / LOCK)

    # -- asking ------------------------------------------------------------------
    def _work(self, entry: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not entry.get("job"):
            return None
        try:
            return self.jobs.status(entry["job"])
        except ProjectError:
            return None

    def view(self) -> List[Dict[str, Any]]:
        """Every entry in order, with the state of its render."""
        found = []
        for entry in self._read():
            try:
                name = self.store.open(entry["project"]).data["name"]
            except ProjectError:
                continue            # its folder was deleted
            work = self._work(entry)
            state = FAILED if entry.get("error") else work["state"] if work else QUEUED
            found.append({"project": entry["project"], "name": redact.text(name),
                          "quality": entry["quality"], "state": state, "job": work,
                          "error": entry.get("error") or (work or {}).get("error")})
        return found

    # -- starting ------------------------------------------------------------------
    def add(self, projects: Sequence[str], quality: str, engine: str) -> None:
        """Put them at the end. What was over leaves the list; what waits is not doubled."""
        with self._lock():
            kept = []
            for entry in self._read():
                work = self._work(entry)
                if not entry.get("error") and (work is None
                                               or work["state"] in ACTIVE + (INTERRUPTED,)):
                    kept.append(entry)
            waiting = {(entry["project"], entry["quality"]) for entry in kept
                       if not self._running(entry)}
            fresh = [{"project": project, "quality": quality, "engine": engine, "job": None,
                      "tries": 0, "at": now()} for project in projects
                     if (project, quality) not in waiting]
            if len(kept) + len(fresh) > jobs_module.MAX_WAITING:
                raise ProjectError("the queue holds %d renders at most" % jobs_module.MAX_WAITING,
                                   "busy")
            self._write(kept + fresh)

    def _running(self, entry: Dict[str, Any]) -> bool:
        return (self._work(entry) or {}).get("state") == jobs_module.RUNNING

    def go_on(self, asked: bool = True) -> List[str]:
        """Start what never started or was cut short. Returns the projects started again.

        ``asked`` False is a server looking by itself: a job that only seems dead (a
        computer that wakes up looks like that) is left alone until the next look,
        and one that was cut short three times waits for a person.
        """
        again = []      # type: List[str]
        seen = set()    # type: set
        while True:
            with self._lock():      # taken for one entry at a time: checking a plan is slow
                entries = self._read()
                entry = next((item for item in entries if self._key(item) not in seen
                              and self._due(item, asked)), None)
                if entry is None:
                    return again
                seen.add(self._key(entry))
                before = entry["job"]
                try:
                    project = self.store.open(entry["project"])
                    if before:
                        jobs_module.salvage(project, before)
                    entry["job"] = self.jobs.submit(project, entry["quality"],
                                                    entry["engine"])["job"]
                    entry["tries"] = 1 if asked else entry.get("tries", 0) + 1
                    if before:
                        again.append(project.id)
                except (ProjectError, PlanError, RuntimeError) as exc:
                    if getattr(exc, "code", "") == "busy":
                        return again
                    entry["error"] = jobs_module.explain(exc)
                self._write(entries)

    @staticmethod
    def _key(entry: Dict[str, Any]):
        return entry["project"], entry["quality"], entry["at"]

    def _due(self, entry: Dict[str, Any], asked: bool) -> bool:
        if entry.get("error"):
            return False
        work = self._work(entry)
        if work is None:
            return True
        if work["state"] != INTERRUPTED:
            self._silent.discard(entry["job"])
            return False
        if asked:
            return True
        sure = bool(work["finished"]) or entry["job"] in self._silent
        self._silent.add(entry["job"])
        return sure and entry.get("tries", 0) < TRIES

    def stop(self) -> int:
        """Cancel all that waits or runs, the last first so that nothing starts meanwhile."""
        with self._lock():
            entries = self._read()
            left = [entry for entry in entries if entry["job"]
                    and self._work(entry) and self._work(entry)["state"] != INTERRUPTED]
            self._write(left)
        count = sum(1 for entry in entries if entry not in left and not entry.get("error"))
        for entry in reversed(left):
            if self._work(entry)["state"] in ACTIVE:
                self.jobs.cancel(entry["job"])
                count += 1
        return count

    # -- looking after it --------------------------------------------------------------
    def keep(self) -> None:
        """Take up again, now and then later, what was cut short. For a server."""
        def look() -> None:
            while True:
                if self.path.is_file():
                    try:
                        self.go_on(asked=False)
                    except (ProjectError, OSError):
                        pass        # somebody else holds it: the next look will do
                if self._stop.wait(ROUND):
                    return

        self._keeper = threading.Thread(target=look, name="democut-queue", daemon=True)
        self._keeper.start()

    def close(self) -> None:
        self._stop.set()
        if self._keeper:
            self._keeper.join(5.0)


def finished(queue: Queue, project, episode: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The render that is already a final of a project's plan as it is, with its number."""
    for output in reversed(project.data["outputs"]):
        if output["quality"] != "final" or output.get("hook") or project.cut_changed(output):
            continue
        folder = project.folder / output["folder"]
        try:
            made = json.loads((folder / "edit-plan.json").read_text(encoding="utf-8"))
            work = queue.jobs.status(output["job"])
            if (work["state"] == DONE and (folder / "final.mp4").is_file()
                    and made.get("episode") == episode):
                return work
        except (OSError, ValueError, ProjectError):
            continue
    return None
