"""The notebook: what the user read on their posts, and what it says of their videos.

    project.json            "results": one reading per post and per moment
    ~/DemoCut/.decisions.json    what the user decided each month

Nobody goes and fetches anything: the user copies the figures from their own
screens, a day and a week after posting. What the video was made of (look, length,
opening, voice) comes from its render, never from memory.

Small numbers lie. Two groups are compared only when each has :data:`ENOUGH`
videos read a week after posting, on one platform, and a difference is only told
when it holds for most pairs of videos. It is a lead, never a proof.
"""

from __future__ import annotations

import datetime
import json
import re
import statistics
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from democut import platforms, post, presets, redact, style
from democut import platform_support as plat
from democut.project import Project, ProjectError, Store, _FileLock

# When a figure still speaks of that moment, in hours since posting.
WINDOWS = {"24h": (18, 48), "7d": (144, 240)}  # type: Dict[str, Tuple[int, int]]
MARKS = tuple(WINDOWS)
COUNTS = ("views", "likes", "comments", "shares", "saves", "followers")
FIGURES = COUNTS + ("average_seconds",)
MOST, MAX_WATCHED = 10 ** 11, 3600
ENOUGH = 5              # videos on each side of a comparison
CLEAR = 0.75            # of the pairs, for a difference to be told
LENGTHS = ((20, "under 20 s"), (30, "20 to 30 s"), (45, "30 to 45 s"), (60, "45 to 60 s"))
SIDES = ("look", "length", "opening", "shows", "voice", "series", "language")
FILE = ".decisions.json"
MAX_DECISION = 500


def moment(text: str) -> datetime.datetime:
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")


def hours(posted: str, read: str) -> float:
    return (moment(read) - moment(posted)).total_seconds() / 3600.0


def in_time(reading: Dict[str, Any], posted: str) -> bool:
    """Whether the figures were read when their name says. The date of the post may change."""
    first, last = WINDOWS[reading["mark"]]
    return first <= hours(posted, reading["at"]) <= last


def mark_at(age: float) -> Optional[str]:
    return next((name for name, (first, last) in WINDOWS.items() if first <= age <= last), None)


def due(item: Dict[str, Any], readings: Iterable[Dict[str, Any]], today: str) -> Optional[str]:
    """The figure to read on that post now, if there is one."""
    mark = mark_at(hours(item["at"], today))
    return None if mark is None or any(one["mark"] == mark for one in readings) else mark


def log(project: Project, job: str, platform: str, figures: Dict[str, Any], at: str,
        mark: Optional[str] = None) -> Dict[str, Any]:
    """Keep what the user read on one post. The same moment given twice is a correction."""
    posted = _posted(project, job, platform)
    age = hours(posted["at"], at)
    if age < 0:
        raise ProjectError("at: the video was not online yet, it was posted on %s" % posted["at"])
    mark = mark or mark_at(age)
    if mark is None:
        raise ProjectError("the video has been online for %s: figures are kept at 24 h and at "
                           "7 days. Say which one these are in mark" % _age(age))
    problems = []
    for name, value in figures.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not (
                0 <= value <= (MAX_WATCHED if name == "average_seconds" else MOST)):
            problems.append("%s: %r is not a figure" % (name, value))
    if "views" not in figures:
        problems.append("views: required")
    if problems:
        raise ProjectError(problems)
    reading = dict({name: figures[name] for name in FIGURES if name in figures},
                   job=job, platform=platform, mark=mark, at=at)
    with project.editing() as data:
        kept = [item for item in data.get("results", []) if _key(item) != _key(reading)]
        data["results"] = sorted(kept + [reading], key=lambda item: item["at"])
    return reading


def forget(project: Project, job: str, platform: str, mark: str) -> None:
    gone = {"job": job, "platform": platform, "mark": mark}
    if not any(_key(item) == _key(gone) for item in project.data.get("results", [])):
        raise ProjectError("there is no %s figure of that video on %s" % (mark, platform),
                           "not_found")
    with project.editing() as data:
        data["results"] = [item for item in data["results"] if _key(item) != _key(gone)]


def doubts(reading: Dict[str, Any], posted: str, others: Iterable[Dict[str, Any]]) -> List[str]:
    """What looks like a slip of the keyboard, or cannot be compared."""
    said = []
    if not in_time(reading, posted):
        said.append("read %s after posting: kept, but left out of the %s comparisons"
                    % (_age(hours(posted, reading["at"])), reading["mark"]))
    if any(reading.get(name, 0) > reading["views"] for name in COUNTS[1:]):
        said.append("more reactions than views: check the figures")
    for other in others:
        early, late = sorted((reading, other), key=lambda item: item["at"])
        if early is not late and late["views"] < early["views"]:
            said.append("fewer views than before: check the figures")
            break
    return said


def _posted(project: Project, job: str, platform: str) -> Dict[str, Any]:
    for item in project.data.get("posted", []):
        if (item["job"], item["platform"]) == (job, platform):
            return item
    raise ProjectError("%s is not marked as online on %s: mark_posted says when it was"
                       % (job, platform), "not_found")


def _key(item: Dict[str, Any]) -> Tuple[str, str, str]:
    return item["job"], item["platform"], item["mark"]


def _age(age: float) -> str:
    return "%d hours" % age if age < 48 else "%d days" % (age / 24)


# -- what a video is made of ------------------------------------------------------------------------
def made_of(project: Project, job: str) -> Dict[str, Any]:
    """The sides of a video one can choose again, read in the plan that was rendered."""
    folder = next((project.folder / item["folder"] for item in project.data["outputs"]
                   if item["job"] == job), None)
    try:
        plan = json.loads((folder / "edit-plan.json").read_text(encoding="utf-8"))
        first = plan["scenes"][0]
    except (OSError, ValueError, AttributeError, KeyError, IndexError):
        return {}
    seconds = float(plan.get("total_duration") or 0)
    return {
        "seconds": round(seconds, 1), "hook": _words(first), "keyword": plan.get("keyword") or "",
        "look": _look(plan, folder),
        "length": length(seconds) if seconds else None,
        "opening": opening(first), "shows": first["type"],
        "voice": post.voice_kind((plan.get("rendered_with") or {}).get("voice")),
        "series": (plan.get("episode") or {}).get("series"),
        "language": plan.get("language")}


def _look(plan: Dict[str, Any], folder: Path) -> str:
    """The one it wore: a plan that chose none still has the default of that day."""
    try:
        report = json.loads((folder / "render-report.json").read_text(encoding="utf-8"))
        return report["style"]["knobs"]["look"]
    except (OSError, ValueError, KeyError, TypeError):
        return style.resolve(plan.get("style") or {}, plan.get("preset", presets.DEFAULT))[0]


def _words(scene: Dict[str, Any]) -> str:
    said = scene.get("voice") or scene.get("headline") or scene.get("title") or ""
    return said.replace("*", "")


def length(seconds: float) -> str:
    return next((name for limit, name in LENGTHS if seconds < limit), "60 s and more")


def opening(scene: Dict[str, Any]) -> str:
    """How the first words hold somebody back: a question, a number, or a plain sentence."""
    said = " ".join(str(scene.get(key) or "") for key in ("voice", "headline", "title"))
    return "question" if "?" in said else "number" if re.search(r"\d", said) else "statement"


# -- the whole notebook -----------------------------------------------------------------------------
def posts(store: Store, today: str) -> List[Dict[str, Any]]:
    """Every video said to be online, the latest first, with its figures."""
    return sorted((item for project in store.list() for item in of(project, today)),
                  key=lambda one: one["at"], reverse=True)


def of(project: Project, today: str) -> List[Dict[str, Any]]:
    """The posts of one project."""
    found = []
    for item in project.data.get("posted", []):
        readings = sorted((one for one in project.data.get("results", [])
                           if (one["job"], one["platform"]) == (item["job"], item["platform"])),
                          key=lambda one: one["at"])
        facts = made_of(project, item["job"])
        found.append({
            "project": project.id, "name": project.data["name"], "job": item["job"],
            "platform": item["platform"], "at": item["at"], "url": item.get("url", ""),
            "client": bool(project.data.get("client")), "made_of": facts,
            "due": due(item, readings, today),
            "old": hours(item["at"], today) > WINDOWS["7d"][1],
            "figures": [dict({name: one.get(name) for name in FIGURES}, mark=one["mark"],
                             at=one["at"], in_time=in_time(one, item["at"]), **rates(one, facts))
                        for one in readings]})
    return found


def rates(reading: Dict[str, Any], facts: Dict[str, Any]) -> Dict[str, Any]:
    """What does not depend on how many people saw it. None: the user did not copy enough."""
    given = [reading[name] for name in ("likes", "comments", "shares", "saves")
             if name in reading]
    views, seconds = reading["views"], facts.get("seconds")
    watched = reading.get("average_seconds")
    return {"reactions": round(sum(given) / views, 4) if given and views else None,
            "watched": round(watched / seconds, 3) if watched is not None and seconds else None}


def compared(found: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """For each platform and each side of the videos, the groups and what they say."""
    told = []
    for platform in platforms.PLATFORMS:
        weekly = []
        for item in found:
            week = next((one for one in item["figures"] if one["mark"] == "7d"
                         and one["in_time"]), None)
            if item["platform"] == platform and week and not item["client"]:
                weekly.append((item["made_of"], week))
        for side in SIDES:
            groups = {}  # type: Dict[str, List[Dict[str, Any]]]
            for facts, week in weekly:
                if facts.get(side):
                    groups.setdefault(facts[side], []).append(week)
            if groups:
                told.append({"platform": platform, "side": side,
                             "groups": [_group(name, groups[name]) for name in sorted(
                                 groups, key=lambda name: (-len(groups[name]), name))],
                             "finding": finding(groups)})
    return told


def _group(name: str, weeks: List[Dict[str, Any]]) -> Dict[str, Any]:
    enough = len(weeks) >= ENOUGH
    return {"value": name, "videos": len(weeks), "enough": enough,
            "views": _median([one["views"] for one in weeks]) if enough else None,
            "reactions": _median([one["reactions"] for one in weeks]) if enough else None,
            "watched": _median([one["watched"] for one in weeks]) if enough else None}


def _median(values: List[Any]) -> Optional[float]:
    known = [value for value in values if value is not None]
    return round(statistics.median(known), 4) if len(known) >= ENOUGH else None


def finding(groups: Dict[str, List[Dict[str, Any]]]) -> Optional[Dict[str, Any]]:
    """The best group against all the others that are large enough, or None: too few videos."""
    large = {name: [one["views"] for one in weeks] for name, weeks in groups.items()
             if len(weeks) >= ENOUGH}
    if len(large) < 2:
        return None
    best = max(sorted(large), key=lambda name: statistics.median(large[name]))
    others = [views for name in large if name != best for views in large[name]]
    wins = sum(1.0 if one > other else 0.5 if one == other else 0.0
               for one in large[best] for other in others)
    share = wins / (len(large[best]) * len(others))
    return {"best": best, "share": round(share, 2), "clear": share >= CLEAR,
            "videos": len(large[best]), "others": len(others)}


def coverage(found: List[Dict[str, Any]]) -> Dict[str, int]:
    """How many of the posts that are over a week old have their week's figures."""
    old = [item for item in found if item["old"]]
    return {"posts": len(found), "old": len(old),
            "read": sum(any(one["mark"] == "7d" for one in item["figures"]) for item in old)}


# -- decisions --------------------------------------------------------------------------------------
def decisions(root: Path) -> List[Dict[str, str]]:
    """What the user decided, the latest month first."""
    try:
        kept = json.loads((Path(root) / FILE).read_text(encoding="utf-8"))
        return [{"month": month, "text": kept[month]} for month in sorted(kept, reverse=True)
                if re.match(r"^\d{4}-\d{2}$", month) and isinstance(kept[month], str)]
    except (OSError, ValueError, TypeError):
        return []


def decide(root: Path, month: str, text: str) -> List[Dict[str, str]]:
    """Keep the month's decision. An empty text takes it away."""
    text = redact.text(" ".join(text.split()))
    if len(text) > MAX_DECISION:
        raise ProjectError("text: expected %d characters at most" % MAX_DECISION)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    with _FileLock(root / (FILE + ".lock")):
        kept = {item["month"]: item["text"] for item in decisions(root)}
        kept.pop(month, None)
        if text:
            kept[month] = text
        plat.write_text(root / FILE, json.dumps(kept, indent=2, ensure_ascii=False) + "\n")
    return decisions(root)
