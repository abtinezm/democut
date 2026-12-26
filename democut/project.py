"""A DemoCut project: one folder that holds everything about one video.

    my-app/
      project.json      inputs, style, comments, notes, revisions, outputs
      inputs/           what the user gave, copied under safe names
      plan/             edit-plan.json, the plan that will be rendered
      revisions/        every version of the plan, numbered
      previews/         stills, contact sheets and style boards
      outputs/r1/       one folder per render

``project.json`` is the only state. Whoever drives DemoCut -- an AI client, the
local API, the Studio, two of them at once -- reads it before each operation and
writes it under a lock, so nobody works from a stale copy.

Inside a project a plan names its sources by input id (``"source": "demo-clip"``).
The paths are filled in here, from the list of inputs and nothing else: a plan
written by a model cannot make the renderer read any other file.
"""

from __future__ import annotations

import copy
import datetime
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

from democut import ffmpeg, lengths, notes, presets, redact, sniff
from democut import platform_support as plat
from democut import style as style_module
from democut import text as text_module
from democut.plan import EditPlan, PlanError

FILE = "project.json"
FORMAT = "democut-project"
VERSION = 1
ROOT_ENV = "DEMOCUT_PROJECTS"

MAX_PROJECTS = 500
MAX_INPUTS = 60
MAX_COMMENTS = 200
MAX_COMMENT_CHARS = 2000
MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 80 * 1024 * 1024
MAX_AUDIO_BYTES = 1024 * 1024 * 1024
MAX_VIDEO_BYTES = 8 * 1024 * 1024 * 1024
# Past this a recording is used where it is, unless a copy is asked for.
COPY_LIMIT = 300 * 1024 * 1024
MAX_SIDE = 16384

VISUAL = (sniff.IMAGE, sniff.VIDEO, sniff.GIF)
MOVING = (sniff.VIDEO, sniff.GIF)
WRITTEN = (sniff.TEXT, sniff.MARKDOWN, "repo")

# What Chromium, and so the motion engine, plays without help.
PLAYABLE_CODECS = ("h264", "vp8", "vp9", "av1")
PLAYABLE_SUFFIXES = (".mp4", ".mov", ".webm")

ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_RESERVED = re.compile(r"^(?:con|prn|aux|nul|com\d|lpt\d)$")

# Never read, whoever asks: keys, passwords and the folders that hold them.
_PRIVATE_FOLDERS = {".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".gcloud",
                    ".password-store", "keychains"}
_PRIVATE_NAMES = re.compile(
    r"(?i)^(?:\.env(?:\..*)?|.*\.env|\.netrc|_netrc|\.npmrc|\.pypirc|\.git-credentials|"
    r"id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)?|credentials(?:\.\w+)?|secrets?\.\w+|"
    r".*\.(?:pem|key|p12|pfx|kdbx|keystore|jks))$")


class ProjectError(ValueError):
    """A request about a project that cannot be served, and why."""

    def __init__(self, problems, code: str = "invalid"):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        self.code = code        # "invalid", "not_found" or "busy"
        super().__init__("; ".join(self.problems))


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def slug(value: str, fallback: str = "item", limit: int = 28) -> str:
    """``Démo vidéo (2).MP4`` -> ``demo-video-2-mp4``."""
    plain = text_module.strip_accents(value).lower()
    plain = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:limit].strip("-")
    if not plain:
        plain = fallback
    return "x-" + plain if _RESERVED.match(plain) else plain


def _unique(wanted: str, taken) -> str:
    name, count = wanted, 1
    while name in taken:
        count += 1
        name = "%s-%d" % (wanted, count)
    return name


def default_root() -> Path:
    chosen = os.environ.get(ROOT_ENV)
    return Path(chosen).expanduser() if chosen else Path.home() / "DemoCut"


# --------------------------------------------------------------------------
# Locking
# --------------------------------------------------------------------------

class _FileLock(object):
    """One writer at a time, across processes, without ``fcntl``.

    ``O_EXCL`` is atomic on every system Python runs on. A lock left behind by a
    process that died is broken after ``STALE`` seconds: nothing holds one for
    longer than it takes to write a small JSON file.
    """

    STALE = 20.0
    PATIENCE = 30.0

    def __init__(self, path: Path):
        self.path = path

    def __enter__(self):
        deadline = time.monotonic() + self.PATIENCE
        while True:
            try:
                handle = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(handle)
                return self
            except FileNotFoundError:
                raise ProjectError("this project was deleted", "not_found")
            except (FileExistsError, PermissionError):
                # Windows answers PermissionError while the other side deletes it.
                try:
                    if time.time() - self.path.stat().st_mtime > self.STALE:
                        self.path.unlink()
                        continue
                except OSError:
                    pass
            if time.monotonic() > deadline:
                raise ProjectError("the project is being changed by someone else: "
                                   "try again", "busy")
            time.sleep(0.02)

    def __exit__(self, *_):
        try:
            self.path.unlink()
        except OSError:
            pass


# --------------------------------------------------------------------------
# The store
# --------------------------------------------------------------------------

class Store(object):
    """Every project under one folder."""

    def __init__(self, root=None):
        self.root = Path(root).expanduser().resolve() if root else default_root().resolve()

    def create(self, name: str, language: Optional[str] = None,
               goal: str = "") -> "Project":
        name = " ".join((name or "").split())
        if not name or len(name) > 80:
            raise ProjectError("name: expected 1 to 80 characters")
        self.root.mkdir(parents=True, exist_ok=True)
        wanted = slug(name, "project")
        for attempt in range(MAX_PROJECTS):
            identifier = wanted if not attempt else "%s-%d" % (wanted, attempt + 1)
            folder = self.root / identifier
            try:
                folder.mkdir()
                break
            except FileExistsError:
                continue
        else:
            raise ProjectError("too many projects named %r" % name)
        project = Project(folder)
        project.data = {
            "format": FORMAT, "version": VERSION, "id": identifier, "name": name,
            "language": language, "goal": goal.strip(), "created": now(), "updated": now(),
            "inputs": [], "style": {}, "comments": [], "revision": 0, "revisions": [],
            "outputs": [], "next_output": 1, "next_comment": 1,
        }
        project.write()
        from democut import signing
        usual = signing.habit(self.root)
        if usual != signing.DEFAULT:
            try:
                project.set_signature(usual)
            except ProjectError:        # the user's brand went away since
                pass
        return project

    def open(self, identifier: str) -> "Project":
        if not isinstance(identifier, str) or not ID.match(identifier):
            raise ProjectError("project: %r is not a project id" % (identifier,), "not_found")
        folder = self.root / identifier
        if not (folder / FILE).is_file():
            raise ProjectError("no project %r: create_project makes one, list_projects "
                               "lists them" % identifier, "not_found")
        project = Project(folder)
        project.read()
        return project

    def list(self) -> List["Project"]:
        found = []
        if self.root.is_dir():
            for folder in sorted(self.root.iterdir()):
                if ID.match(folder.name) and (folder / FILE).is_file():
                    try:
                        found.append(self.open(folder.name))
                    except ProjectError:
                        continue
        found.sort(key=lambda project: project.data.get("updated", ""), reverse=True)
        return found[:MAX_PROJECTS]


# --------------------------------------------------------------------------
# One project
# --------------------------------------------------------------------------

class Project(object):
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.data = {}  # type: Dict[str, Any]

    # -- state -------------------------------------------------------------
    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def plan_path(self) -> Path:
        return self.folder / "plan" / "edit-plan.json"

    def read(self) -> None:
        for attempt in range(5):
            try:
                data = json.loads((self.folder / FILE).read_text(encoding="utf-8"))
                break
            except PermissionError:     # Windows, while the file is being replaced
                time.sleep(0.05)
            except (OSError, ValueError) as exc:
                raise ProjectError("%s cannot be read: %s" % (FILE, exc))
        else:
            raise ProjectError("%s cannot be read" % FILE, "busy")
        if data.get("format") != FORMAT or data.get("version") != VERSION:
            raise ProjectError("%s was not written by this version of DemoCut" % FILE)
        # The folder is the identity: a copied folder is another project.
        data["id"] = self.folder.name
        self.data = data

    def write(self) -> None:
        self.data["updated"] = now()
        plat.write_text(self.folder / FILE,
                        json.dumps(self.data, indent=2, ensure_ascii=False) + "\n")

    @contextmanager
    def editing(self) -> Iterator[Dict[str, Any]]:
        """Read, change, write, with nobody else in between."""
        with _FileLock(self.folder / ".lock"):
            self.read()
            yield self.data
            self.write()

    # -- inputs ------------------------------------------------------------
    def input(self, reference: str) -> Dict[str, Any]:
        found = self.find_input(reference)
        if not found:
            raise ProjectError("no input %r in this project: it has %s"
                               % (redact.paths(str(reference)), self._input_list()),
                               "not_found")
        return found

    def find_input(self, reference: Any) -> Optional[Dict[str, Any]]:
        """By id, by the name the file had, or by its path inside the project."""
        if not isinstance(reference, str):
            return None
        reference = reference.strip()
        for record in self.data["inputs"]:
            if reference == record["id"]:
                return record
        for record in self.data["inputs"]:
            stored = record.get("stored", "")
            if reference == record["name"] or (stored and reference in (
                    stored, "../" + stored, "../" + record.get("playable", ""))):
                return record
        return None

    def _input_list(self, kinds: Optional[Sequence[str]] = None) -> str:
        names = [record["id"] for record in self.data["inputs"]
                 if not kinds or record["kind"] in kinds]
        return ", ".join(names) or "none yet (add_inputs adds some)"

    def input_path(self, record: Dict[str, Any], playable: bool = False) -> Path:
        """The file behind an input, checked to still be the one that was added."""
        if playable and record.get("playable"):
            return self.folder / record["playable"]
        if record.get("stored"):
            return self.folder / record["stored"]
        path = Path(record["path"])
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        if size != record.get("bytes"):
            raise ProjectError("input %s was moved or changed since it was added (%s): "
                               "add it again" % (record["id"], redact.paths(str(path))))
        return path

    def sources(self) -> List[Dict[str, str]]:
        """Everything readable: ``{input, name, text}``, secrets removed."""
        found = []
        for record in self.data["inputs"]:
            files = record.get("files") or (
                [{"name": record["name"], "stored": record["stored"]}]
                if record["kind"] in (sniff.TEXT, sniff.MARKDOWN) else [])
            for item in files:
                try:
                    data = (self.folder / item["stored"]).read_bytes()
                except OSError:
                    continue
                found.append({"input": record["id"], "name": item["name"],
                              "text": redact.text(sniff.decode(data) or "")})
        return found

    def add_file(self, path, mode: str = "auto", name: Optional[str] = None,
                 move: bool = False) -> List[Dict[str, Any]]:
        """Add one file or one folder. ``mode``: auto, copy or reference."""
        online = self._listed(str(path))
        if online and online[0].get("url"):
            return [self._add_online(*online)]
        original = (Path(online[0]["path"]) / online[1] if online
                    else Path(str(path)).expanduser())
        if not original.is_absolute():
            raise ProjectError("%s: give the full path of the file, starting from the disk"
                               % path)
        try:
            source = original.resolve(strict=True)
        except (OSError, RuntimeError):
            raise ProjectError("%s: no such file" % redact.paths(str(original)), "not_found")
        for candidate in (original, source):
            refuse_private(candidate)
        if source.is_dir():
            return self._add_folder(source)
        if not source.is_file():
            raise ProjectError("%s: not a regular file" % redact.paths(str(original)))
        return [self._add_regular(source, name or original.name, mode, move)]

    def _listed(self, reference: str) -> Optional[Tuple[Dict[str, Any], str]]:
        """``my-repo/docs/shot.png``: a picture the scan of a repo input listed."""
        first, _, rest = reference.replace("\\", "/").partition("/")
        record = self.find_input(first) if rest else None
        if record and record["kind"] == "repo" and rest in record.get("media_found", ()):
            return record, rest
        return None

    def _add_online(self, record: Dict[str, Any], path: str) -> Dict[str, Any]:
        """A picture of a repository that was read on GitHub, if its licence allows it."""
        from democut import repo_online

        folder = Path(tempfile.mkdtemp(prefix="democut-link-"))
        try:
            found, about = repo_online.picture(record, path, folder)
            return self.add_picture(found, last_part(path), about)
        finally:
            shutil.rmtree(str(folder), ignore_errors=True)

    def add_picture(self, source: Path, name: str, about: Dict[str, Any]) -> Dict[str, Any]:
        """A picture or a recording fetched for this project. ``about``: its ``url`` and the
        ``credit`` its licence asks for."""
        return self._add_regular(source, name, "copy", True, about)

    def _add_regular(self, source: Path, name: str, mode: str, move: bool,
                     about: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        refuse_private(Path(last_part(name)))   # an upload says what it was called
        name = clean_name(name)
        found = sniff.sniff(source)
        if not found.kind:
            raise ProjectError("%s: %s" % (name, found.reason))
        size = source.stat().st_size
        limit = {sniff.IMAGE: MAX_IMAGE_BYTES, sniff.GIF: MAX_IMAGE_BYTES,
                 sniff.AUDIO: MAX_AUDIO_BYTES, sniff.VIDEO: MAX_VIDEO_BYTES
                 }.get(found.kind, MAX_TEXT_BYTES)
        if size > limit:
            raise ProjectError("%s: %s is over the %s limit for this kind of file"
                               % (name, human_size(size), human_size(limit)))
        record = dict(about or {}, kind=found.kind, mime=found.mime, name=name, bytes=size)
        if found.kind not in (sniff.TEXT, sniff.MARKDOWN):
            record["media"] = self._probe(source, found.kind, name)
            if found.kind == sniff.GIF and not sniff.moves(source):
                record["kind"] = sniff.IMAGE
                record["media"].update(duration=0.0, fps=None)
        copied = mode == "copy" or move or (
            mode == "auto" and (size <= COPY_LIMIT or found.kind != sniff.VIDEO))
        return self._admit(record, source, found.suffix, copied, move)

    @staticmethod
    def _probe(source: Path, kind: str, name: str) -> Dict[str, Any]:
        info = ffmpeg.probe(source, exact_duration=kind in MOVING)
        size = info.display_size() if kind != sniff.AUDIO else None
        if kind != sniff.AUDIO and not (size and min(size) > 0):
            raise ProjectError("%s: its size cannot be read, the file is damaged" % name)
        if size and max(size) > MAX_SIDE:
            raise ProjectError("%s: %dx%d is over the %d pixel limit"
                               % (name, size[0], size[1], MAX_SIDE))
        if kind in MOVING + (sniff.AUDIO,) and not info.duration:
            raise ProjectError("%s: its duration cannot be read, the file is damaged" % name)
        return {"width": size[0] if size else None, "height": size[1] if size else None,
                "duration": round(info.duration or 0.0, 3) if kind != sniff.IMAGE else 0.0,
                "fps": info.video.fps if info.video and kind in MOVING else None,
                "codec": info.video.codec if info.video and kind != sniff.AUDIO else None,
                "has_audio": bool(info.has_audio)}

    def _reserve(self, record: Dict[str, Any], wanted: str) -> str:
        """An id nobody else has. The record appears in the project when complete."""
        with self.editing() as data:
            if len(data["inputs"]) >= MAX_INPUTS:
                raise ProjectError("a project holds %d inputs at most" % MAX_INPUTS)
            reserved = data.setdefault("reserved", [])
            taken = {item["id"] for item in data["inputs"]} | set(reserved)
            identifier = _unique(wanted, taken)
            reserved.append(identifier)
        record["id"] = identifier
        return identifier

    def _finish(self, record: Dict[str, Any], keep: bool) -> None:
        with self.editing() as data:
            data["reserved"] = [item for item in data.get("reserved", [])
                                if item != record["id"]]
            if keep:
                record["added"] = now()
                data["inputs"].append(record)

    def _admit(self, record: Dict[str, Any], source: Path, suffix: str, copied: bool,
               move: bool) -> Dict[str, Any]:
        identifier = self._reserve(record, slug(Path(record["name"]).stem, record["kind"]))
        folder = self.folder / "inputs"
        folder.mkdir(exist_ok=True)
        made = []  # type: List[Path]
        keep = False
        try:
            if copied:
                stored = folder / (identifier + suffix)
                made.append(stored)
                if move:
                    os.replace(str(source), str(stored))
                else:
                    shutil.copyfile(str(source), str(stored))
                record["stored"] = "inputs/" + stored.name
            else:
                record["path"] = str(source)
            if record["kind"] in MOVING and not plays(record, suffix):
                playable = folder / (identifier + ".play.mp4")
                made.append(playable)
                make_playable(self.folder / record["stored"] if copied else source, playable)
                record["playable"] = "inputs/" + playable.name
            keep = True
        finally:
            if not keep:
                for path in made:
                    if path.exists():
                        path.unlink()
            self._finish(record, keep)
        return record

    def add_text(self, text: str, name: str = "notes.md", url: Optional[str] = None
                 ) -> Dict[str, Any]:
        """Source material that did not come from a file: pasted, or fetched."""
        data = text.encode("utf-8")
        if not text.strip():
            raise ProjectError("%s: the text is empty" % name)
        if len(data) > MAX_TEXT_BYTES:
            raise ProjectError("%s: over the %s limit" % (name, human_size(MAX_TEXT_BYTES)))
        name = clean_name(name)
        found = sniff.sniff_bytes(data[:sniff.HEAD], name)
        if found.kind not in (sniff.TEXT, sniff.MARKDOWN):
            raise ProjectError("%s: %s" % (name, found.reason or "this is not text"))
        record = {"kind": found.kind, "mime": found.mime, "name": name, "bytes": len(data)}
        if url:
            record["url"] = url
        identifier = self._reserve(record, slug(Path(name).stem, "text"))
        record["stored"] = "inputs/%s%s" % (identifier, found.suffix)
        keep = False
        try:
            plat.write_text(self.folder / record["stored"], text)
            keep = True
        finally:
            self._finish(record, keep)
        return record

    def _add_folder(self, source: Path) -> List[Dict[str, Any]]:
        from democut import repo

        if source == Path(source.anchor) or source == Path.home().resolve():
            raise ProjectError("this is a whole disk or home folder: give the project's folder")
        if self.folder.resolve() == source or source in self.folder.resolve().parents:
            raise ProjectError("this folder contains the DemoCut project itself")
        scan = repo.scan(source)
        if not scan["files"]:
            return self._add_media_folder(source, scan["media"])
        record = {"name": source.name, "path": str(source), "metadata": scan["metadata"],
                  "media_found": scan["media"]}
        return [self.add_documents(record, scan["files"])]

    def add_documents(self, record: Dict[str, Any], texts: Sequence[Tuple[str, str]]
                      ) -> Dict[str, Any]:
        """What a repository says of itself: ``record`` with the files it was read in."""
        record = dict({"kind": "repo", "bytes": 0}, **record)
        record["metadata"] = redact.deep(record["metadata"])
        identifier = self._reserve(record, slug(record["name"], "repo"))
        keep = False
        try:
            files = []
            for name, text in texts:
                stored = "inputs/%s/%s" % (identifier, clean_name(name))
                plat.write_text(self.folder / stored, text)
                files.append({"name": name, "stored": stored})
            record["files"] = files
            keep = True
        finally:
            self._finish(record, keep)
        return record

    def _add_media_folder(self, source: Path, media: Sequence[str]) -> List[Dict[str, Any]]:
        """A folder of recordings: what is directly in it."""
        added, problems = [], []
        for name in media:
            if "/" in name:
                continue
            try:
                added.append(self._add_regular(source / name, name, "auto", False))
            except ProjectError as exc:
                problems.extend(exc.problems)
        if not added:
            raise ProjectError(problems or ["%s: no README, no package file and no media in "
                                            "this folder" % source.name])
        return added

    def remove_input(self, reference: str) -> Dict[str, Any]:
        with self.editing() as data:
            record = self.input(reference)
            users = self._used_by(record)
            if users:
                raise ProjectError("input %s is used by the current plan (%s): change the "
                                   "plan first" % (record["id"], ", ".join(users)))
            data["inputs"] = [item for item in data["inputs"] if item is not record]
            if (data.get("highlight") or {}).get("input") == record["id"]:
                data["highlight"] = None
        # Only ever the project's own copies: a referenced file is the user's.
        for name in [record.get("stored"), record.get("playable")] + [
                item["stored"] for item in record.get("files", [])]:
            if name:
                path = self.inside(name)
                if path.is_file():
                    path.unlink()
        shutil.rmtree(str(self.folder / "previews" / record["id"]), ignore_errors=True)
        return record

    def _used_by(self, record: Dict[str, Any]) -> List[str]:
        plan = self.plan() or {}
        users = [scene.get("id", "?") for scene in _scenes(plan)
                 if record["id"] in [scene.get("source")]
                 + [panel.get("source") for panel in _panels(scene)]]
        for key in ("voice", "music"):
            if isinstance(plan.get(key), dict) and plan[key].get("file") == record["id"]:
                users.append(key)
        return users

    # -- files -------------------------------------------------------------
    def inside(self, relative: str) -> Path:
        """A path of this project, or an error. Never one outside of it."""
        parts = str(relative).replace("\\", "/").split("/")
        if (not relative or any(part in ("", ".", "..") or part.startswith(".")
                                or ":" in part or "\x00" in part for part in parts)):
            raise ProjectError("%r is not a file of this project" % str(relative)[:120],
                               "not_found")
        root = self.folder.resolve()
        path = root.joinpath(*parts).resolve()
        if root not in path.parents:
            raise ProjectError("%r is not a file of this project" % str(relative)[:120],
                               "not_found")
        return path

    def relative(self, path) -> str:
        return Path(path).resolve().relative_to(self.folder.resolve()).as_posix()

    # -- plan --------------------------------------------------------------
    def plan(self, revision: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """The current plan, or an old one, its sources written as input ids."""
        number = self.data["revision"] if revision is None else revision
        if not number:
            return None
        path = self.folder / "revisions" / ("%04d.json" % number)
        if not path.is_file():
            raise ProjectError("no revision %d: there are %d"
                               % (number, len(self.data["revisions"])), "not_found")
        return json.loads(path.read_text(encoding="utf-8"))

    def compile(self, plan: Any, notices: Optional[List[str]] = None) -> Dict[str, Any]:
        """The plan the renderer reads: ids become paths, the look is the project's.

        ``notices`` receives what a comment had taken out of it.
        """
        from democut import jsonschema, plan_schema

        problems = jsonschema.problems(plan, plan_schema.schema())
        if problems:
            raise PlanError(problems)
        if (plan.get("voice") or {}).get("engine") == "elevenlabs":
            raise PlanError(["voice.engine: elevenlabs is a paid service, so it is only started "
                             "by a person: python -m democut render --voice-engine elevenlabs"])
        built = copy.deepcopy(plan)
        owed = []       # type: List[str]
        for where, holder, kinds in _file_fields(built):
            reference = holder[where[-1]]
            record = self.find_input(reference)
            label = "".join(where)
            if not record or record["kind"] not in kinds:
                problems.append("%s: %r is not %s of this project (%s)" % (
                    label, redact.paths(str(reference)),
                    "an audio input" if kinds == (sniff.AUDIO,) else "a picture or recording",
                    self._input_list(kinds)))
                continue
            try:
                path = self.input_path(record, playable=True)
            except ProjectError as exc:
                problems.extend("%s: %s" % (label, item) for item in exc.problems)
                continue
            if record.get("credit") and record["credit"] not in owed:
                owed.append(record["credit"])
            inside = record.get("stored") or record.get("playable")
            holder[where[-1]] = "../" + self.relative(path) if inside else str(path)
        if (built.get("voice") or {}).get("dir"):
            problems.append("voice.dir: not available in a project; add the take as an input "
                            "and name it in voice.file")
        if problems:
            raise PlanError(problems)
        built["style"] = dict(self.data["style"])
        # Whose logo ends the video is the user's decision, and a file outside of
        # the inputs: whatever a plan says of it is not listened to.
        built.pop("end_card", None)
        card = self.end_card()
        if card:
            built["end_card"] = card
        built.pop("episode", None)
        number = self.episode()
        if number:
            built["episode"] = number
            if not built.get("voice"):      # the same person speaks from one to the next
                built["voice"] = dict(self._series()["voice"])
        # Nor is how long it is meant to be: another length is another version.
        built.pop("length", None)
        if self.length() != lengths.SHORT:
            built["length"] = self.length()
        # Nor is what the video promotes: only the user knows. Nor who gets thanked.
        words = dict(built.pop("post", None) or {})
        words.pop("promotes", None)
        words.pop("credit", None)
        words.pop("credits", None)
        if owed:                        # a licence asks for it, whoever wrote the plan
            words["credits"] = owed
        if self.promotes():
            words["promotes"] = self.promotes()
        if self.signing()["credit"]:
            words["credit"] = True
        if words:
            built["post"] = words
        removed = notes.enforce(built, notes.rules(self.data["comments"]))
        if notices is not None:
            notices.extend(removed)
        return built

    def validate(self, plan: Any, notices: Optional[List[str]] = None
                 ) -> Tuple[Dict[str, Any], EditPlan]:
        """Compile a plan and apply every rule the renderer has. Raises PlanError."""
        from democut import motion

        built = self.compile(plan, notices)
        checked = EditPlan(built, base_dir=str(self.folder / "plan"),
                           path=str(self.plan_path))
        try:
            motion.validate_sources(checked)
        except motion.MotionError as exc:
            raise PlanError([str(exc)])
        return built, checked

    def save_plan(self, plan: Dict[str, Any], author: str, summary: str,
                  resolves: Sequence[str] = (), notices: Optional[List[str]] = None
                  ) -> Tuple[int, EditPlan]:
        """Validate, then make this the current plan. Older ones stay readable."""
        plan = copy.deepcopy(plan)
        asked = plan.pop("style", None)
        with self.editing() as data:
            if asked:
                data["style"] = _checked_style(asked, data["style"], notices)
            known = {item["id"] for item in data["comments"]}
            unknown = [item for item in resolves if item not in known]
            if unknown:
                raise ProjectError("no comment %s" % ", ".join(unknown), "not_found")
            built, checked = self.validate(plan, notices)
            number = len(data["revisions"]) + 1
            plat.write_text(self.folder / "revisions" / ("%04d.json" % number),
                            json.dumps(plan, indent=2, ensure_ascii=False) + "\n")
            self._write_plan(built)
            data["revisions"].append({
                "number": number, "at": now(), "author": author,
                "summary": summary.strip()[:300], "scenes": len(checked.scenes)})
            data["revision"] = number
            for comment in data["comments"]:
                if comment["id"] in resolves:
                    comment.update(status="done", revision=number)
        return number, checked

    def _write_plan(self, built: Dict[str, Any]) -> None:
        plat.write_text(self.plan_path,
                        json.dumps(built, indent=2, ensure_ascii=False) + "\n")

    def refresh_plan(self) -> Optional[EditPlan]:
        """Write the current plan again, with today's style and paths."""
        plan = self.plan()
        if plan is None:
            return None
        built, checked = self.validate(plan)
        self._write_plan(built)
        return checked

    # -- what the user says of the project -------------------------------------
    def update(self, given: Dict[str, Any]) -> None:
        """Change the name, the goal, the language, the order of the inputs, the
        moment that matters most, the day it is planned for or its number in its
        series. What is not in ``given`` stays."""
        from democut import series

        with self.editing() as data:
            if "name" in given:
                name = " ".join(given["name"].split())
                if not name or len(name) > 80:
                    raise ProjectError("name: expected 1 to 80 characters")
                data["name"] = name
            if "goal" in given:
                data["goal"] = given["goal"].strip()
            if "language" in given:
                data["language"] = given["language"] or None
            if "order" in given:
                places = {identifier: at for at, identifier in enumerate(given["order"])}
                for identifier in places:
                    self.input(identifier)
                # Inputs left out keep their order, after the others.
                data["inputs"].sort(key=lambda item: places.get(item["id"], len(places)))
            if "promotes" in given:
                data["promotes"] = given["promotes"]
            if "planned" in given:
                data["planned"] = str(series.day(given["planned"])) if given["planned"] else None
            if "episode" in given:
                self._number(data, given["episode"])
            if "highlight" in given:
                data["highlight"] = self._highlight(given["highlight"])

    def _highlight(self, asked: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not asked:
            return None
        record = self.input(asked["input"])
        if record["kind"] not in VISUAL:
            raise ProjectError("highlight: %s is not a picture or a recording" % record["id"])
        at = asked.get("at") if record["kind"] in MOVING else None
        if at is not None and at >= record["media"]["duration"]:
            raise ProjectError("highlight: %s lasts %.2f seconds: there is nothing at %.2f"
                               % (record["id"], record["media"]["duration"], at))
        return {"input": record["id"], "at": at}

    # -- its series ------------------------------------------------------------
    def episode(self) -> Optional[Dict[str, Any]]:
        """What the plan's ``episode`` becomes: the name of the series and the number."""
        record = self._series()
        return record and {"series": record["name"], "number": self.data["series"]["number"]}

    def _series(self) -> Optional[Dict[str, Any]]:
        from democut import series
        return series.of(self)

    def _number(self, data: Dict[str, Any], number: Optional[int]) -> None:
        from democut import series

        mine = data.get("series")
        if number is None:
            data["series"] = None
            return
        if not mine:
            raise ProjectError("episode: this project is in no series: create_series adds it "
                               "to one")
        for other in series.episodes(Store(self.folder.parent), mine["id"]):
            if other.id != self.id and other.data["series"]["number"] == number:
                raise ProjectError("episode: %s is already episode %d" % (other.id, number))
        data["series"] = {"id": mine["id"], "number": number}

    # -- its other versions ----------------------------------------------------
    def length(self) -> str:
        """short, or long: which window the whole video is held to."""
        return self.data.get("length") or lengths.SHORT

    def product(self) -> str:
        """What the video is about. A version is named after what it is a version of."""
        return (self.data.get("version_of") or {}).get("name") or self.data["name"]

    # -- who it is made for ----------------------------------------------------
    def clients(self):
        from democut.clients import Clients
        return Clients(self.folder.parent)

    def signing(self) -> Dict[str, Any]:
        """Whose mark ends the video, and whether its texts name DemoCut."""
        from democut import signing
        return signing.of(self)

    def client(self) -> Optional[Dict[str, Any]]:
        """The brand this video is made for, if there is one."""
        return self.clients().open(self.data["client"]) if self.data.get("client") else None

    def end_card(self) -> Optional[Dict[str, Any]]:
        """What the plan's ``end_card`` becomes. None: the one DemoCut signs."""
        from democut import signing
        return signing.end_card(self)

    def set_client(self, identifier: Optional[str]) -> List[str]:
        """Make this video for a client, or for nobody again.

        The client's colour becomes the accent unless somebody chose another one.
        """
        notices = []  # type: List[str]
        wanted = self.clients().open(identifier) if identifier else None
        if wanted and wanted["mine"]:
            raise ProjectError("client: %s is the user's own brand, not a client: "
                               "set_signature with brand puts it on a video" % identifier)
        with self.editing() as data:
            before = self._brand()
            data["client"] = identifier or None
            self._recolour(data, before, notices)
            self._refresh_quietly()
        return notices

    def set_signature(self, given: Dict[str, Any]) -> List[str]:
        """Whose mark ends the user's own video, and whether its texts name DemoCut."""
        from democut import signing

        notices = []  # type: List[str]
        if given.get("signature") == "brand" and not self.clients().mine():
            raise ProjectError(signing.NO_BRAND)
        with self.editing() as data:
            before = self._brand()
            for key in signing.DEFAULT:
                if key in given:
                    data[key] = given[key]
            self._recolour(data, before, notices)
            self._refresh_quietly()
        return notices

    def _brand(self) -> Optional[Dict[str, Any]]:
        """The profile this video ends on, a client's or the user's own."""
        from democut import signing

        try:
            if self.data.get("client"):
                return self.client()
            return self.clients().mine() if signing.of(self)["signature"] == "brand" else None
        except ProjectError:
            return None

    def _recolour(self, data: Dict[str, Any], before: Optional[Dict[str, Any]],
                  notices: List[str]) -> None:
        """The accent follows the brand, unless somebody chose another one."""
        wanted, chosen = self._brand(), data["style"].get("accent")
        if chosen is None or (before and chosen == before["accent"]):
            data["style"].pop("accent", None)
            if wanted and wanted["accent"]:
                data["style"] = _checked_style({"accent": wanted["accent"]}, data["style"],
                                               notices)

    # -- once it is made -------------------------------------------------------
    def promotes(self) -> Optional[str]:
        """What the video advertises: ``nothing``, ``own``, ``paid``, or None: nobody said."""
        return self.data.get("promotes") or ("paid" if self.data.get("client") else None)

    def tick(self, job: str, platform: str, step: str, done: bool) -> None:
        """Keep a box of the posting list as the user left it."""
        with self.editing() as data:
            ticked = data.setdefault("ticks", {}).setdefault(job, {}).setdefault(platform, [])
            if done and step not in ticked:
                ticked.append(step)
            elif not done and step in ticked:
                ticked.remove(step)

    def cut_changed(self, output: Dict[str, Any], hook: Optional[str] = None) -> bool:
        """Whether the plan would no longer make the video of that render.

        ``hook`` asks it of the plan with another of its openings.
        """
        from democut import openings

        # Read around the video, or not in it yet.
        words = ("post", "keyword", "hook_variants")
        try:
            before, today = ({key: value for key, value in (
                openings.opened_by(plan, chosen) if chosen else plan).items() if key not in words}
                for plan, chosen in ((self.plan(output["revision"]) or {}, output.get("hook")),
                                     (self.plan() or {}, hook)))
        except ProjectError:
            return True
        return before != today

    def aside(self, output: Dict[str, Any]) -> bool:
        """Whether that render was made to compare, with an opening that is not the one kept."""
        return bool(output.get("hook")) and self.cut_changed(output)

    def mark_posted(self, job: str, platform: str, url: str, at: str, online: bool) -> None:
        with self.editing() as data:
            kept = [item for item in data.get("posted", [])
                    if (item["job"], item["platform"]) != (job, platform)]
            if online:
                kept.append({"job": job, "platform": platform, "at": at, "url": url})
            data["posted"] = sorted(kept, key=lambda item: item["at"])

    def send(self, job: str, platform: str) -> Optional[Dict[str, Any]]:
        """What became of that video on its way to the user's Buffer account."""
        return next((item for item in self.data.get("sends", [])
                     if (item["job"], item["platform"]) == (job, platform)), None)

    # -- style and comments --------------------------------------------------
    def preset(self) -> str:
        """The preset of the current plan: it decides what a style leaves unsaid."""
        named = (self.plan() or {}).get("preset")
        return named if named in presets.available() else presets.DEFAULT

    def set_style(self, values: Dict[str, Any], reset: bool = False) -> List[str]:
        notices = []  # type: List[str]
        with self.editing() as data:
            data["style"] = _checked_style(values, {} if reset else data["style"], notices)
            self._refresh_quietly()
        return notices

    def _refresh_quietly(self) -> None:
        # A plan that no longer validates (a moved rush) is not this change's fault.
        try:
            self.refresh_plan()
        except (PlanError, ProjectError):
            pass

    def comment(self, text: str, scene: Optional[str] = None,
                origin: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Keep a comment, and apply at once what it settles by itself.

        ``origin`` says who made it and about which moment of which render, when
        it came from a review.
        """
        text = text.strip()
        if not text or len(text) > MAX_COMMENT_CHARS:
            raise ProjectError("text: expected 1 to %d characters" % MAX_COMMENT_CHARS)
        with self.editing() as data:
            if len(data["comments"]) >= MAX_COMMENTS:
                raise ProjectError("a project holds %d comments at most" % MAX_COMMENTS)
            if scene:
                known = [item.get("id") for item in _scenes(self.plan() or {})]
                if known and scene not in known:
                    raise ProjectError("no scene %r in the plan: it has %s"
                                       % (scene, ", ".join(map(str, known))), "not_found")
            read = notes.read(text, scene, style_module.resolve(data["style"], self.preset())[0])
            record = {"id": "c%d" % data["next_comment"], "text": text, "scene": scene,
                      "status": "open" if read.pending else "done", "at": now(),
                      "applied": read.applied, "to_do": read.unread}
            record.update(origin or {})
            data["next_comment"] += 1
            data["comments"].append(record)
            if read.style:
                data["style"] = _checked_style(read.style, data["style"])
            self._refresh_quietly()
        return record

    def remove_comment(self, identifier: str) -> Dict[str, Any]:
        """Forget a comment. The style it chose stays: set_style changes that."""
        with self.editing() as data:
            for record in data["comments"]:
                if record["id"] == identifier:
                    data["comments"].remove(record)
                    self._refresh_quietly()
                    return record
        raise ProjectError("no comment %r in this project" % identifier, "not_found")

    # -- outputs -------------------------------------------------------------
    def new_output(self, quality: str, engine: str, hook: Optional[str] = None
                   ) -> Dict[str, Any]:
        with self.editing() as data:
            number = data["next_output"]
            data["next_output"] = number + 1
            record = {"job": "%s.r%d" % (self.id, number), "folder": "outputs/r%d" % number,
                      "quality": quality, "engine": engine, "revision": data["revision"],
                      "at": now()}
            if hook:
                record["hook"] = hook
            data["outputs"].append(record)
        (self.folder / record["folder"]).mkdir(parents=True, exist_ok=True)
        return record

    # -- views ---------------------------------------------------------------
    def view(self) -> Dict[str, Any]:
        """The project as it may leave this machine: no home folder, no secret."""
        data = self.data
        return redact.deep({
            "id": self.id, "name": data["name"], "language": data.get("language"),
            "goal": data.get("goal", ""), "highlight": data.get("highlight"),
            "client": data.get("client"), "signing": self.signing(),
            "reviews": data.get("reviews", []),
            "promotes": self.promotes(), "posted": data.get("posted", []),
            "series": data.get("series"), "episode": self.episode(),
            "planned": data.get("planned"),
            "length": self.length(), "version_of": data.get("version_of"),
            "created": data["created"],
            "updated": data["updated"], "folder": str(self.folder),
            "inputs": [self.input_view(record) for record in data["inputs"]],
            "style": style_module.complete(data["style"], self.preset()),
            "style_chosen": sorted(data["style"]),
            "shades": style_module.shades(data["style"], self.preset()),
            "comments": data["comments"], "revision": data["revision"],
            "revisions": data["revisions"], "outputs": data["outputs"],
        })

    def input_view(self, record: Dict[str, Any]) -> Dict[str, Any]:
        seen = {key: record[key] for key in
                ("id", "kind", "name", "bytes", "media", "metadata", "media_found", "url",
                 "credit", "seen_on", "gestures", "added") if key in record}
        seen["mode"] = "copy" if record.get("stored") or record.get("files") else "reference"
        if record.get("stored"):
            seen["file"] = record["stored"]
        if record.get("files"):
            seen["files"] = [item["stored"] for item in record["files"]]
        return redact.deep(seen)


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------

def _scenes(plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    scenes = plan.get("scenes")
    return [scene for scene in scenes if isinstance(scene, dict)] if isinstance(
        scenes, list) else []


def _panels(scene: Dict[str, Any]) -> List[Dict[str, Any]]:
    panels = scene.get("panels")
    return [panel for panel in panels if isinstance(panel, dict)] if isinstance(
        panels, list) else []


def _file_fields(plan: Dict[str, Any]) -> Iterator[Tuple[Tuple[str, ...], Dict, Tuple]]:
    """Every place where a plan names a file: ``(path, holder, kinds allowed)``."""
    for group in ("scenes", "hook_variants"):
        for index, scene in enumerate(plan.get(group) or []):
            where = "%s[%d]." % (group, index)
            if "source" in scene:
                yield (where, "source"), scene, MOVING if scene["type"] == "capture" else VISUAL
            for at, panel in enumerate(_panels(scene)):
                yield ("%spanels[%d]." % (where, at), "source"), panel, VISUAL
    for key in ("voice", "music"):
        if isinstance(plan.get(key), dict) and plan[key].get("file") is not None:
            yield (key + ".", "file"), plan[key], (sniff.AUDIO,)


def _checked_style(values: Any, base: Dict[str, Any],
                   notices: Optional[List[str]] = None) -> Dict[str, Any]:
    problems = []  # type: List[str]
    kept = style_module.parse(values, problems, notices)
    if problems:
        raise style_module.StyleError(problems)
    return style_module.merge(kept, base)


def refuse_private(path: Path) -> None:
    if (_PRIVATE_NAMES.match(path.name)
            or any(part.lower() in _PRIVATE_FOLDERS for part in path.parts)):
        raise ProjectError("%s: DemoCut does not read keys, passwords or environment files"
                           % path.name)


def last_part(name: str) -> str:
    """Of a path a client gave, whatever system it came from."""
    return re.split(r"[\\/]", str(name))[-1]


def clean_name(name: str) -> str:
    """A name safe to show and to store."""
    last = "".join(char for char in last_part(name) if char.isprintable() and char not in '<>:"|?*')
    return last.strip(" .")[:120] or "file"


def human_size(size: float) -> str:
    for unit in ("B", "KB", "MB"):
        if size < 1024:
            return "%d %s" % (size, unit)
        size /= 1024.0
    return "%.1f GB" % size


def plays(record: Dict[str, Any], suffix: str) -> bool:
    return (record["kind"] == sniff.VIDEO and suffix in PLAYABLE_SUFFIXES
            and record["media"]["codec"] in PLAYABLE_CODECS)


def make_playable(source: Path, target: Path) -> None:
    """An H.264 copy the browser inside the motion engine can play.

    Same displayed size, padded to even numbers, so a rectangle measured on the
    original is right on the copy.
    """
    ffmpeg.ffmpeg(["-i", str(source), "-map", "0:v:0", "-map", "0:a:0?",
                   "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,format=yuv420p",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                   "-c:a", "aac", "-movflags", "+faststart", str(target)])
