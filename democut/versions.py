"""Another version of a video: longer, or in another language.

A version is a project of its own, beside the first one: it has its own plan, its
own renders and its own comments, so nothing done to one can break the other. It
remembers what it was made from.
"""

from __future__ import annotations

import copy
import shutil
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

from democut import draft as draft_module, lengths, notes
from democut.plan import EditPlan
from democut.project import Project, ProjectError, Store

TRANSLATED, LONG = "translated", "long"
KINDS = (LONG, TRANSLATED)
# What the user decided once for this subject. Not the rest: where it was posted, planned or
# reviewed, and its number in a series, are about one video.
_KEPT = ("style", "goal", "highlight", "promotes", "client", "signature", "credit",
         "link", "next_comment")


class Made(NamedTuple):
    project: Project
    revision: int
    checked: EditPlan
    created: bool           # False: the version was there, it has a new revision
    notes: List[str]


def language_of(project: Project) -> str:
    return str((project.plan() or {}).get("language") or project.data.get("language") or "")


def existing(store: Store, source: Project, length: str, language: str) -> Optional[Project]:
    """The version of ``source`` that has this length and this language."""
    return next((other for other in store.list()
                 if (other.data.get("version_of") or {}).get("project") == source.id
                 and other.length() == length and language_of(other)[:2] == language[:2]), None)


def family(store: Store, project: Project) -> List[Dict[str, Any]]:
    """The project, what it was made from and every version of them, the first one first."""
    known = {other.id: other for other in store.list()}
    root = project
    for _ in range(len(known)):     # a hand-edited file may turn in circles
        parent = known.get((root.data.get("version_of") or {}).get("project"))
        if parent is None:
            break
        root = parent
    kept = [root.id]
    for identifier in kept:         # grows while it is read: the versions of versions
        kept += [other.id for other in known.values() if other.id not in kept
                 and (other.data.get("version_of") or {}).get("project") == identifier]
    return [{"project": identifier, "name": known[identifier].data["name"],
             "language": language_of(known[identifier]) or None,
             "length": known[identifier].length()} for identifier in kept if identifier in known]


def long_draft(store: Store, source: Project) -> draft_module.Draft:
    """The long draft of ``source``, not saved. Refuses before anything is made."""
    if source.length() == lengths.LONG:
        raise ProjectError("this project is a long version already: draft_plan starts it again")
    there = existing(store, source, lengths.LONG, language_of(source))
    if there:
        raise ProjectError("the long version is there already: %s. draft_plan starts it again, "
                           "set_plan changes it" % there.id)
    return draft_module.make(source, True, lengths.LONG)


def save(store: Store, source: Project, plan: Dict[str, Any], author: str, summary: str,
         length: str, name: str = "", resolves: Sequence[str] = ()) -> Made:
    """Make the version, or give the translation that is there a new revision."""
    language = plan["language"]
    project = existing(store, source, length, language)
    created, said = project is None, []     # type: bool, List[str]
    if project is None:
        mark = language[:2].upper() if length == source.length() else "60 s"
        project = store.create(name or "%s (%s)" % (source.product()[:70].strip(), mark), language)
    try:
        _follow(source, project, plan, length, created, said)
        known = {comment["id"] for comment in project.data["comments"]}
        number, checked = project.save_plan(plan, author, summary,
                                            [item for item in resolves if item in known], said)
    except BaseException:
        if created:                 # half a project helps nobody
            shutil.rmtree(str(project.folder), ignore_errors=True)
        raise
    if not created:
        said.append("%s was there: this is its revision %d, the ones before stay in its history"
                    % (project.id, number))
    return Made(project, number, checked, created, said)


def _follow(source: Project, project: Project, plan: Dict[str, Any], length: str, created: bool,
            said: List[str]) -> None:
    """Give ``project`` the material of ``source``, and when it is new what was decided there."""
    with project.editing() as data:
        if created:
            data.update({key: copy.deepcopy(source.data[key]) for key in _KEPT
                         if key in source.data})
            data["length"] = length
            data["version_of"] = {"project": source.id, "name": source.product()}
            data["comments"] = _comments(source, length, said)
        there = {record["id"]: record for record in data["inputs"]}
        music = (plan.get("music") or {}).get("file")
        for record in source.data["inputs"]:
            other = there.get(record["id"])
            if other:
                if (other["name"], other["bytes"]) != (record["name"], record["bytes"]):
                    raise ProjectError("input %s is not the same file in %s: rename or remove it "
                                       "there first" % (record["id"], project.id))
                continue
            if draft_module.is_take(record) and record["id"] != music:
                said.append("%s was recorded for the other version, so it is not in this one"
                            % record["name"])
                continue
            for stored in [record.get("stored"), record.get("playable")] + [
                    item.get("stored") for item in record.get("files", [])]:
                if stored:
                    target = project.folder / stored
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(str(source.inside(stored)), str(target))
            data["inputs"].append(copy.deepcopy(record))


def _comments(source: Project, length: str, said: List[str]) -> List[Dict[str, Any]]:
    """What the user asked holds here too, except what is about the length or a scene that a
    longer video does not have."""
    kept, left = [], []     # type: List[Dict[str, Any]], List[str]
    for comment in source.data["comments"]:
        if length != source.length() and (
                comment.get("scene") or notes.rules([comment]).duration is not None):
            left.append(comment["text"])
            continue
        kept.append({key: copy.deepcopy(value) for key, value in comment.items()
                     if key not in ("revision", "job", "moment")})
    if left:
        said.append("not followed here, as it is about the short version: %s" % "; ".join(
            "« %s »" % item[:80] for item in left[:5]))
    return kept
