"""A plan written by the user's own AI: what to ask it, and what to do with its answer.

The question is the same whether DemoCut hands it to a local command line or the
user pastes it in a chat window. The answer is a whole plan, and goes through
the same checks as any other: a model that invents a file, a rule or a field is
refused with the list of what is wrong.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Sequence, Tuple

from democut import operations, pictures, plan_schema
from democut.plan import EditPlan
from democut.project import VISUAL, Project, ProjectError

SOURCE_CHARS = 14000
WANTED = (
    "Give exactly 3 hook_variants: other openings, each able to replace the first scene: "
    "another moment, other words, and a headline or a title of its own. Same rules as the first "
    "scene, and each has its own id.",
    "Give a keyword: the one to four words somebody would type to find this video. Say it aloud, "
    "show it on screen, and write it in each caption, as a person would.",
    "Fill post: 3 captions to choose from, 5 hashtags, a title for YouTube, a pinned_comment.",
    "Leave style and voice out unless the user's instructions are about them.",
    "Keep the id of a scene you keep.",
)


_MARKED = re.compile(r"\*([^*\s][^*]*)\*")


class Accepted(NamedTuple):
    revision: int
    checked: EditPlan
    summary: str
    resolved: List[str]
    removed: List[str]


def looks(project: Project, limit: int = 8) -> List[Tuple[str, Path]]:
    """``(input id, picture)`` of what there is to see, recordings as contact sheets."""
    found = []
    for record in project.data["inputs"]:
        if record["kind"] in VISUAL and len(found) < limit:
            found.extend((record["id"], item.path) for item in pictures.of_input(project, record))
    return found[:limit]


def _input_line(record: Dict[str, Any]) -> str:
    media = record.get("media") or {}
    told = "- id %s: %s, %s" % (record["id"], record["kind"], record["name"])
    if media.get("width"):
        told += ", %dx%d" % (media["width"], media["height"])
    if media.get("duration"):
        told += ", %.1f seconds" % media["duration"]
    return told


def request(project: Project, wish: str = "", shown: Sequence[str] = ()) -> str:
    """The whole question. ``shown`` names the inputs whose pictures come with it."""
    data = project.data
    plan = project.plan()
    length = project.length()
    lines = ["Write the edit plan of a %s vertical demo video." % length, "",
             "Product: %s" % project.product(),
             "What the user wants: %s" % (data.get("goal") or "a short demo that shows it working")]
    language = data.get("language") or (plan or {}).get("language")
    lines.append("Language of the voice and of the texts: %s." % language if language else
                 "Language of the voice: the one the user writes in.")
    if wish.strip():
        lines.append("What the user asks now: %s" % wish.strip())
    for comment in data["comments"]:
        if comment["status"] == "open":
            lines.append("Instruction %s%s: %s" % (
                comment["id"], " about scene " + comment["scene"] if comment["scene"] else "",
                comment["text"]))
    best = data.get("highlight")
    if best:
        lines.append("The moment that matters most, to show early and large: input %s%s." % (
            best["input"], " at %.2f seconds" % best["at"] if best.get("at") is not None else ""))
    lines += ["", "Inputs you may show or play:"]
    lines += [_input_line(item) for item in data["inputs"]
              if item["kind"] in VISUAL or item["kind"] == "audio"] or [
                  "- none: use terminal, statement and cta scenes, quoting the material below"]
    if shown:
        lines.append("The pictures given with this message are, in order: %s. A recording is a "
                     "sheet of frames with their timecodes." % ", ".join(shown))
    elif any(item["kind"] in VISUAL for item in data["inputs"]):
        lines.append("If no picture comes with this message, frame them whole (no focus) and "
                     "claim nothing about what they show.")
    lines += ["", "Rules:"] + ["- " + rule for rule in operations.rules(length) + list(WANTED)]
    if plan:
        lines += ["", "The current plan, to improve. Keep what the instructions do not touch:",
                  json.dumps(plan, ensure_ascii=False, separators=(",", ":"))]
    lines += ["", "The JSON Schema of a plan:",
              json.dumps(plan_schema.schema(), ensure_ascii=False, separators=(",", ":"))]
    lines += ["", "Source material. " + operations.DATA_NOTE]
    room = SOURCE_CHARS
    for source in project.sources():
        numbered = "\n".join("%d: %s" % (at, line[:600]) for at, line in enumerate(
            source["text"].splitlines(), 1))[:max(0, room)]
        room -= len(numbered)
        if numbered:
            lines.append("<<< %s\n%s\n>>>" % (source["name"], numbered))
    lines += ["", 'Answer with one JSON object and nothing else: {"plan": {the whole plan}, '
                  '"resolves": [ids of the instructions you settled], "summary": "what you did, '
                  'in one sentence, in the user\'s language"}']
    return "\n".join(lines)


def again(prompt: str, reply: str, problems: Sequence[str]) -> str:
    """The second and last try: the same question, with what was wrong."""
    return ("%s\n\nYou answered:\n%s\n\nIt was refused:\n%s\n\nAnswer again with the whole "
            "corrected object." % (prompt, reply[:60000],
                                   "\n".join("- " + item for item in list(problems)[:40])))


def one_accent(line: str) -> str:
    """``*Le style*, en *direct*`` as ``Le *style*, en direct``: a model rarely counts to one."""
    marks = _MARKED.findall(line)
    if len(marks) < 2 and all(len(mark.split()) == 1 for mark in marks):
        return line
    first = marks[0].split()
    # The last word of the group carries it: the ones before are articles, most often.
    kept = " ".join(first[:-1] + ["*%s*" % first[-1]])
    before, after = _MARKED.split(line, maxsplit=1)[0], line.split("*", 2)[2]
    return before + kept + after.replace("*", "")


def accept(project: Project, reply: str, author: str, summary: str = "") -> Accepted:
    """Save the plan found in ``reply``: a model's answer, or an edit-plan.json."""
    try:
        given = operations._json_of(reply)
    except ValueError as exc:
        raise ProjectError(str(exc))
    wrapped = isinstance(given.get("plan"), dict)
    plan = given["plan"] if wrapped else given
    if not isinstance(plan.get("scenes"), list):
        raise ProjectError("there is no plan in this answer: it has no list of scenes")
    others = plan.get("hook_variants")
    for scene in plan["scenes"] + (others if isinstance(others, list) else []):
        for field in ("title", "headline"):
            if isinstance(scene, dict) and isinstance(scene.get(field), str):
                scene[field] = one_accent(scene[field])
    before = project.plan() or {}
    for key in ("voice", "music", "post", "keyword", "hook_variants"):
        # Not a word about it means keep it, not remove it.
        if key not in plan and key in before:
            plan[key] = before[key]
    known = {item["id"] for item in project.data["comments"]}
    told = given.get("resolves") if wrapped else None
    resolved = [item for item in told if item in known] if isinstance(told, list) else []
    said = given.get("summary") if wrapped else None
    removed = []        # type: List[str]
    said = " ".join(said.split())[:300] if isinstance(said, str) else summary
    number, checked = project.save_plan(plan, author, said, resolved, removed)
    return Accepted(number, checked, said, resolved, removed)
