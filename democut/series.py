"""Videos that belong together: one name, one voice, a number each.

    ~/DemoCut/.series/outils-du-lundi/
      series.json       name, language, voice, client, whether the look changes

An episode is a project like any other, which says ``{"id": ..., "number": 2}`` of
its series. The projects are the only list of episodes: deleting a folder takes
its episode away, and nothing here has to know.

A day may be planned for each. It is a reminder on a calendar: DemoCut posts
nothing, on that day or on another.
"""

from __future__ import annotations

import datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from democut import looks, redact
from democut import platform_support as plat
from democut.episode import MAX_NAME
from democut.project import ID, Project, ProjectError, Store, _FileLock, now, slug

FOLDER, FILE = ".series", "series.json"
MAX_SERIES, AT_ONCE = 100, 12
VARY, SAME = "vary", "same"
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
SPOKEN = ("engine", "name", "rate", "speed")


class Series(object):
    """Every series under one store of projects."""

    def __init__(self, store_root):
        self.root = Path(store_root) / FOLDER

    def names(self) -> List[str]:
        if not self.root.is_dir():
            return []
        return sorted(folder.name for folder in self.root.iterdir()
                      if ID.match(folder.name) and (folder / FILE).is_file())

    def open(self, identifier: Any) -> Dict[str, Any]:
        if not isinstance(identifier, str) or not ID.match(identifier):
            raise ProjectError("series: %r is not a series id" % (identifier,), "not_found")
        try:
            record = json.loads((self.root / identifier / FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ProjectError("no series %r: create_series makes one, list_projects names "
                               "those there are" % identifier, "not_found")
        record["id"] = identifier
        return record

    def create(self, name: str, **values: Any) -> Dict[str, Any]:
        name = " ".join(name.split())
        if not name or len(name) > MAX_NAME:
            raise ProjectError("name: expected 1 to %d characters" % MAX_NAME)
        identifier = slug(name, "series")
        if identifier in self.names():
            raise ProjectError("there is already a series %r: name it in series to add "
                               "episodes to it" % identifier)
        if len(self.names()) >= MAX_SERIES:
            raise ProjectError("there are %d series already" % MAX_SERIES)
        folder = self.root / identifier
        folder.mkdir(parents=True, exist_ok=True)
        record = dict({"name": name, "language": None, "voice": {}, "client": None, "signing": {},
                       "looks": VARY, "style": {}, "created": now()}, **values)
        with _FileLock(folder / ".lock"):
            plat.write_text(folder / FILE, json.dumps(record, indent=2, ensure_ascii=False) + "\n")
        return self.open(identifier)


def of(project: Project) -> Optional[Dict[str, Any]]:
    """The series of a project, or None: it has none, or its folder went away."""
    mine = project.data.get("series")
    if not mine:
        return None
    try:
        return Series(project.folder.parent).open(mine["id"])
    except ProjectError:
        return None


def episodes(store: Store, identifier: str) -> List[Project]:
    """The projects of a series, in the order of their numbers."""
    return sorted((project for project in store.list()
                   if (project.data.get("series") or {}).get("id") == identifier),
                  key=lambda project: project.data["series"]["number"])


def next_look(first: Optional[str], count: int) -> str:
    """Another look for every episode, the first being the default or a model's."""
    order = list(looks.available())
    at = order.index(first) if first in order else order.index(looks.DEFAULT)
    return order[(at + count) % len(order)]


def spread(days: Sequence[str], start: Optional[str], count: int, taken: Sequence[str] = ()
           ) -> List[str]:
    """``count`` dates on those days of the week, from ``start``, that are not taken."""
    at = day(start) if start else datetime.date.today() + datetime.timedelta(days=1)
    wanted = {DAYS.index(name) for name in days} or set(range(7))
    found = []      # type: List[str]
    while len(found) < count:
        if at.weekday() in wanted and at.isoformat() not in taken:
            found.append(at.isoformat())
        at += datetime.timedelta(days=1)
    return found


def day(value: str) -> datetime.date:
    try:
        found = datetime.datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        found = None
    if found is None or found.year < 2020:
        raise ProjectError("%r is not a date: write 2026-05-12" % value)
    return found


def voice_of(project: Project) -> Dict[str, Any]:
    """Who speaks in a project, unless it is somebody's own recording."""
    said = (project.plan() or {}).get("voice") or {}
    return {} if said.get("file") else {key: said[key] for key in SPOKEN if said.get(key)}


def view(store: Store, record: Dict[str, Any]) -> Dict[str, Any]:
    return redact.deep({
        "id": record["id"], "name": record["name"], "language": record["language"],
        "voice": record["voice"].get("name"), "client": record["client"],
        "looks": record["looks"],
        "episodes": [{
            "project": project.id, "name": project.data["name"],
            "number": project.data["series"]["number"],
            "look": project.data["style"].get("look"),
            "planned": project.data.get("planned"), "revision": project.data["revision"],
            "posted": bool(project.data.get("posted"))}
            for project in episodes(store, record["id"])]})
