"""Renders that go on while somebody asks how they are doing.

One at a time: a render already uses every core, and two would both be slower.
The others wait in line. Each job is a folder of its project (``outputs/r3``) and
a ``job.json`` in it, so another process -- the Studio looking at a render an AI
client started -- reads the same state, and can cancel it too.

A job that stops giving signs of life was killed with its process. It is then
reported as interrupted rather than running for ever.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from democut import activity, ffmpeg, node, openings, redact, venvs
from democut import platform_support as plat
from democut.plan import PlanError
from democut.project import Project, ProjectError, Store, now
from democut.voice import VoiceUnavailable

FILE = "job.json"
CANCEL_FILE = "cancel"
CACHE = ".cache"
QUEUED, RUNNING, DONE = "queued", "running", "done"
FAILED, CANCELLED, INTERRUPTED = "failed", "cancelled", "interrupted"
STATES = (QUEUED, RUNNING, DONE, FAILED, CANCELLED, INTERRUPTED)
ACTIVE = (QUEUED, RUNNING)
MAX_WAITING = 24
PAID_VOICES = ("elevenlabs",)
HEARTBEAT, STALE = 5.0, 45.0
CACHE_LIMIT = 1500 * 1024 * 1024
ENDED = {"state": INTERRUPTED, "message": "the program that rendered it stopped",
         "error": "interrupted: render again"}


class _Job(object):
    """A render of this process."""

    def __init__(self, record: Dict[str, Any], folder: Path, work: Callable):
        self.record = record
        self.folder = folder
        self.work = work
        self.stop = threading.Event()
        self.leaving = False    # stopped because the program ends, not by somebody
        self.written = 0.0
        self.saving = threading.Lock()

    def save(self) -> None:
        with self.saving:
            self.record["alive"] = time.time()
            self.written = time.monotonic()
            try:
                plat.write_text(self.folder / FILE,
                                json.dumps(self.record, indent=2, ensure_ascii=False) + "\n")
            except OSError:
                pass        # a full disk ends the render itself, with a better message

    def beat(self) -> None:
        if time.monotonic() - self.written > HEARTBEAT:
            self.save()

    def cancelled(self) -> bool:
        return self.stop.is_set() or (self.folder / CANCEL_FILE).exists()


def split_id(identifier: Any) -> List[str]:
    if isinstance(identifier, str) and identifier.count(".r") >= 1:
        project, _, number = identifier.rpartition(".r")
        if number.isdigit():
            return [project, number]
    raise ProjectError("%r is not a job id: render gives one" % (identifier,), "not_found")


class Jobs(object):
    def __init__(self, store: Store):
        self.store = store
        self.changed = threading.Condition()
        self._mine = {}         # type: Dict[str, _Job]
        self._line = []         # type: List[_Job]
        self._worker = None     # type: Optional[threading.Thread]
        self._closed = False
        self._listeners = []    # type: List[Callable[[Dict[str, Any]], None]]

    # -- starting ------------------------------------------------------------
    def submit(self, project: Project, quality: str = "draft", engine: str = "auto",
               voice_engine: Optional[str] = None, qa: Optional[bool] = None,
               hook: Optional[str] = None) -> Dict[str, Any]:
        """Queue a render of the current plan. Returns at once.

        ``hook`` renders the version that opens on that one of the plan's openings.
        """
        from democut import cli

        with self.changed:
            if self._closed:
                raise ProjectError("DemoCut is stopping", "busy")
            if len(self._line) >= MAX_WAITING:
                raise ProjectError("%d renders are already waiting" % MAX_WAITING, "busy")
        # An environment variable outranks the plan, and nobody at the other end of
        # a protocol can see it. A paid service is only ever started by a person.
        chosen = os.environ.get("DEMOCUT_VOICE_ENGINE", "").lower() or voice_engine
        if chosen in PAID_VOICES:
            raise ProjectError("%s is a paid voice service: only the command line starts it "
                               "(python -m democut render --voice-engine %s)" % (chosen, chosen))
        # The plan is read and checked now: what is rendered is what was asked,
        # whatever is edited while it waits.
        checked = project.refresh_plan()
        if checked is None:
            raise ProjectError("there is no plan to render: draft_plan makes one, "
                               "set_plan saves yours")
        engine = cli.resolve_engine(engine)
        if hook:
            _, checked = project.validate(openings.opened_by(project.plan(), hook))
        output = project.new_output(quality, engine, hook)
        folder = project.folder / output["folder"]
        wants_qa = quality == "final" if qa is None else qa
        record = {
            "job": output["job"], "project": project.id, "state": QUEUED, "progress": 0.0,
            "message": "waiting for its turn", "quality": quality, "engine": engine,
            "revision": output["revision"], "created": now(), "started": None,
            "finished": None, "seconds": None, "error": None, "warnings": [],
            "duration": None, "qa": None, "hook": hook}  # type: Dict[str, Any]

        def work() -> None:
            _render(project.folder, checked, folder, record, voice_engine, wants_qa)

        job = _Job(record, folder, work)
        job.save()
        with self.changed:
            self._mine[record["job"]] = job
            self._line.append(job)
            if self._worker is None:
                self._worker = threading.Thread(target=self._run, name="democut-render",
                                                daemon=True)
                self._worker.start()
            self.changed.notify_all()
        return self._view(record)

    def _run(self) -> None:
        while True:
            with self.changed:
                if not self._line:
                    self._worker = None
                    return
                job = self._line[0]
            try:
                self._one(job)
            finally:
                with self.changed:
                    if job in self._line:
                        self._line.remove(job)
                    self.changed.notify_all()

    def _one(self, job: _Job) -> None:
        record = job.record
        began = time.monotonic()

        def report(share: float, message: str) -> None:
            self._update(job, progress=round(share, 4), message=message)

        try:
            if job.cancelled():
                raise activity.Cancelled()
            self._update(job, state=RUNNING, started=now(), message="starting", save=True)
            with activity.watching(activity.Activity(report, job.cancelled, self._beat)):
                job.work()
            ending = {"state": DONE, "progress": 1.0, "message": "done"}
        except activity.Cancelled:
            ending = dict(ENDED) if job.leaving else {"state": CANCELLED, "message": "cancelled"}
        except Exception as exc:    # the thread must live on, and say what happened
            ending = {"state": FAILED, "message": "failed", "error": explain(exc)}
        if ending["state"] != DONE:
            _sweep(job.folder)
        ending.update(finished=now(), seconds=round(time.monotonic() - began, 1))
        self._update(job, save=True, **ending)

    def _beat(self) -> None:
        """The render under way gives signs of life for those that wait behind it."""
        with self.changed:
            line = list(self._line)
        for job in line:
            job.beat()

    def _update(self, job: _Job, save: bool = False, **values: Any) -> None:
        with self.changed:
            job.record.update(values)
            self.changed.notify_all()
            seen = self._view(job.record)
            listeners = list(self._listeners)
        if save:
            job.save()
        for listener in listeners:
            try:
                listener(seen)
            except Exception:       # a client that went away is not the render's problem
                pass

    def listen(self, listener: Callable[[Dict[str, Any]], None]) -> None:
        """Be told of every change of the jobs of this process."""
        self._listeners.append(listener)

    # -- asking ----------------------------------------------------------------
    def status(self, identifier: str) -> Dict[str, Any]:
        with self.changed:
            job = self._mine.get(identifier)
            if job:
                return self._view(job.record)
        project_id, number = split_id(identifier)
        project = self.store.open(project_id)
        path = project.folder / "outputs" / ("r" + number) / FILE
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ProjectError("no job %r" % identifier, "not_found")
        if record.get("state") in ACTIVE and time.time() - record.get("alive", 0) > STALE:
            record.update(ENDED)
        return self._view(record)

    def _view(self, record: Dict[str, Any]) -> Dict[str, Any]:
        seen = {key: value for key, value in record.items() if key != "alive"}
        if record["state"] == QUEUED:
            line = [job.record["job"] for job in self._line]
            if record["job"] in line:
                seen["message"] = "waiting, %d before it" % line.index(record["job"])
        return redact.deep(seen)

    def wait(self, identifier: str, seconds: float,
             on_change: Optional[Callable[[Dict[str, Any]], None]] = None,
             cancelled: Optional[Callable[[], bool]] = None) -> Dict[str, Any]:
        """The state once the job is over, or after ``seconds``."""
        deadline = time.monotonic() + seconds
        last = None
        while True:
            seen = self.status(identifier)
            if seen != last and on_change:
                on_change(seen)
            last = seen
            left = deadline - time.monotonic()
            if seen["state"] not in ACTIVE or left <= 0 or (cancelled and cancelled()):
                return seen
            with self.changed:
                self.changed.wait(min(left, 0.5))

    # -- stopping ----------------------------------------------------------------
    def cancel(self, identifier: str) -> Dict[str, Any]:
        seen = self.status(identifier)
        if seen["state"] not in ACTIVE:
            return seen
        with self.changed:
            job = self._mine.get(identifier)
        if job:
            job.stop.set()
            with self.changed:
                waiting = job.record["state"] == QUEUED and job in self._line[1:]
                if waiting:
                    self._line.remove(job)
            if waiting:
                self._update(job, save=True, state=CANCELLED, message="cancelled",
                             finished=now())
        else:       # another process renders it: it looks for this file
            project_id, number = split_id(identifier)
            folder = self.store.open(project_id).folder / "outputs" / ("r" + number)
            plat.write_text(folder / CANCEL_FILE, "")
        return self.wait(identifier, 10.0)

    def active(self) -> List[str]:
        with self.changed:
            return [job.record["job"] for job in self._line]

    def close(self, patience: float = 10.0) -> None:
        """Stop everything and wait for the child processes to be gone."""
        with self.changed:
            self._closed = True
            for job in self._line:
                job.leaving = not job.cancelled()
                job.stop.set()
            worker = self._worker
        if worker:
            worker.join(patience)


def explain(exc: BaseException) -> str:
    """One readable message, without a private path or a whole FFmpeg log."""
    if isinstance(exc, PlanError):
        message = "; ".join(exc.problems)
    elif isinstance(exc, ffmpeg.FFmpegError):
        message = "ffmpeg: %s" % exc
    elif isinstance(exc, (RuntimeError, ValueError, node.NodeUnavailable, venvs.VenvError,
                          VoiceUnavailable)):
        message = str(exc)
    elif isinstance(exc, OSError):
        message = "%s: %s" % (exc.strerror or "file error", exc.filename or "")
    else:
        message = "%s: %s" % (type(exc).__name__, exc)
    return redact.text(message.strip())[:1500]


def _sweep(folder: Path) -> None:
    """What a stopped render leaves: its work files, and never a half video."""
    shutil.rmtree(str(folder / ".work"), ignore_errors=True)
    for name in ("final.mp4", CANCEL_FILE):
        try:
            (folder / name).unlink()
        except OSError:
            pass


def _grouped(warnings: List[str]) -> List[str]:
    """``scene a: x``, ``scene b: x`` -> ``scenes a, b: x``."""
    scenes = {}     # type: Dict[str, List[str]]
    for warning in warnings:
        found = re.match(r"scene ([\w-]+): (.*)$", warning, re.DOTALL)
        scenes.setdefault(found.group(2) if found else warning, []).extend(
            [found.group(1)] if found else [])
    return [text if not names else "scene%s %s: %s" % (
        "s" if len(names) > 1 else "", ", ".join(names), text)
        for text, names in scenes.items()]


def _lend_cache(outputs: Path, folder: Path) -> None:
    """The voices and scenes of the last render, for this one to reuse."""
    shared = outputs / CACHE
    try:
        size = sum(path.stat().st_size for path in shared.rglob("*") if path.is_file())
        if size > CACHE_LIMIT:
            shutil.rmtree(str(shared), ignore_errors=True)
        elif shared.is_dir():
            os.replace(str(shared), str(folder / CACHE))
    except OSError:
        pass        # slower, not wrong


def _return_cache(outputs: Path, folder: Path) -> None:
    try:
        if not (outputs / CACHE).exists():
            os.replace(str(folder / CACHE), str(outputs / CACHE))
    except OSError:
        pass
    shutil.rmtree(str(folder / CACHE), ignore_errors=True)


def salvage(project: Project, identifier: str) -> None:
    """Give the project back what an interrupted render had already made."""
    folder = project.folder / "outputs" / ("r" + split_id(identifier)[1])
    if (folder / CACHE).is_dir():
        _return_cache(project.folder / "outputs", folder)
    _sweep(folder)


def _render(project_folder: Path, plan, folder: Path, record: Dict[str, Any],
            voice_engine: Optional[str], wants_qa: bool) -> None:
    from democut import motion, qa
    from democut import render as render_module

    draft = record["quality"] == "draft"
    outputs = project_folder / "outputs"
    _lend_cache(outputs, folder)
    try:
        if record["engine"] == "motion":
            result = motion.render(plan, folder, voice_engine=voice_engine or "auto",
                                   crf=26 if draft else 18, draft=draft,
                                   share_end=bool(record["hook"]))
        else:
            result = render_module.render(plan, folder, voice_engine=voice_engine or "auto",
                                          crf=30 if draft else 20,
                                          encode_preset="ultrafast" if draft else "medium")
    finally:
        _return_cache(outputs, folder)
    record["warnings"] = [redact.text(item) for item in _grouped(
        list(plan.editorial_warnings()) + list(result.warnings))]
    record["duration"] = round(plan.total_duration, 2)
    if wants_qa:
        activity.stage(0.98, 1.0, "checking the video")
        record["qa"] = qa.run(result.final, folder).status
