"""Posting by hand, in a few minutes: what to paste, what to tick, what is online.

Registered beside the other operations; see :mod:`democut.operations`. Nothing
here talks to a platform.
"""

from __future__ import annotations

import datetime
from typing import Any, Dict, Optional

from democut import buffer, contracts, platforms, post, redact, signing
from democut.contracts import choice, gives, integer, many, maybe, takes, text
from democut.operations import Result, _done, _json, operation
from democut.plan import EditPlan
from democut.project import ProjectError, now

PLATFORM = choice(tuple(platforms.PLATFORMS), "")
STEP = gives(id=text(), need=choice((platforms.MUST, platforms.ADVICE), ""), text=text(),
             source=text("Where the rule was read, empty for plain advice."),
             done={"type": "boolean", "description": "Ticked by the user in the Studio."})

# What became of a send to the user's Buffer: see buffer_ops.
CONFIRMED, SENDING, SENT, UNSURE, ABSENT = "confirmed", "sending", "sent", "unsure", "absent"
SEND = gives(state=choice((CONFIRMED, SENDING, SENT, UNSURE, ABSENT), ""),
             mode=choice(buffer.MODES, ""), channel=text("The account's name."),
             due={"type": ["string", "null"]}, at=text("When it was confirmed, then sent."),
             error=text("Why the last try failed, empty otherwise."), url=text("Buffer's page."))


def newer_post(project) -> Dict[str, Any]:
    """Post words written since a render: they change nothing in the video."""
    return {key: value for key, value in ((project.plan() or {}).get("post") or {}).items()
            if key in ("captions", "hashtags", "title", "pinned_comment")}


def seen(record: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A send without Buffer's ids."""
    if not record:
        return None
    return {"state": record["state"], "mode": record["mode"], "channel": record["channel"],
            "due": record.get("due"), "at": record["at"], "error": record.get("error", ""),
            "url": buffer.HOME}


def approved(project, job: str) -> bool:
    answers = [item for item in project.data.get("reviews", []) if item["job"] == job]
    return bool(answers) and answers[-1]["decision"] == "approved"


def owed(folder) -> list:
    """The lines a licence asks to keep with the video."""
    return _json(folder / "post.json").get("credits") or []


@operation(
    "publishing_kit", "Prepare the post",
    "Everything the user needs to post a finished video by hand on TikTok, Reels and Shorts: one "
    "text per platform, the boxes to tick there (advertising, AI voice, sound) with the page "
    "each rule was read on, and where the keyword is missing. DemoCut never posts: give the "
    "user the texts and the upload page. badge is an optional picture for the README of the "
    "user's own project. promotes null means nobody said whether the video "
    "advertises something: ask, then update_project. It helps, it is not legal advice.",
    takes(["project"], project=contracts.PROJECT, job=contracts.JOB,
          caption=integer("Which of the three captions.", minimum=1, maximum=3, default=1),
          language=text("Of the steps: fr or en. The video's own when left out.",
                        pattern="^[a-z]{2}$")),
    gives(project=text(), job=text(), video=text("Full path of the mp4."),
          cut_changed={"type": "boolean", "description": "The plan's scenes changed since this "
                                                         "render: render again before posting."},
          cover=text("Full path."), subtitles=text("Full path."),
          promotes=contracts.PROMOTES, voice=text("synthetic, cloned, recorded, supplied or "
                                                  "none."),
          keyword=text(), keyword_missing=many(choice(("voice", "screen", "caption"), "")),
          captions=many(text(), "The three to choose from."), pinned_comment=text(),
          assembled=many(text(), "What nobody wrote: put together from the plan's sentences."),
          platforms=many(gives(id=PLATFORM, name=text(), title=text("Empty where there is none."),
                               text=text("To paste whole."), upload=text("The page to open."),
                               steps=many(STEP), posted=maybe(contracts.POSTED),
                               buffer=maybe(SEND))),
          badge=maybe(gives(name=text("What the file is called beside the README."),
                            file=text("Full path of the SVG."), markdown=text())),
          notes=contracts.MESSAGES), reads=True)
def _publishing_kit(app, call, given):
    found = _done(app, given)
    project, folder, job = found["project"], found["folder"], found["work"]["job"]
    resolved = _json(folder / "edit-plan.json")
    # Chosen or changed since: it is looked for in the video as it was made.
    resolved["keyword"] = (project.plan() or {}).get("keyword") or resolved.get("keyword", "")
    plan = EditPlan(resolved, base_dir=str(project.folder / "plan"))
    kit = post.draft(plan, newer_post(project))
    promotes = project.promotes()
    # Said live: turning it on or off asks for no new render.
    thanks = [signing.thanks(plan.language)] if project.signing()["credit"] else []
    voice = post.voice_kind((resolved.get("rendered_with") or {}).get("voice"))
    known = platforms.facts(plan, voice, promotes, bool(project.data.get("client")),
                            approved(project, job))
    made = platforms.texts(plan, kit, owed(folder) + thanks, promotes, given.get("caption", 1))
    ticked = project.data.get("ticks", {}).get(job, {})
    online = {item["platform"]: item for item in project.data.get("posted", [])
              if item["job"] == job}
    missing = [place for place, there in platforms.keyword_places(
        resolved, kit["captions"]).items() if not there
    ] if kit["keyword"] else []
    language = given.get("language") or plan.language
    notes = ["%s: the text has %d characters, the platform takes %d" % (
        platforms.PLATFORMS[name]["name"], length, limit)
        for name, length, limit in platforms.too_long(made)]
    if not kit["keyword"]:
        notes.append("the plan has no keyword: set one to have it checked in the voice, on "
                     "screen and in the captions")
    return Result(redact.deep({
        "project": project.id, "job": job, "video": str(folder / "final.mp4"),
        "cover": str(folder / "cover.png"), "subtitles": str(folder / "captions.srt"),
        "cut_changed": project.cut_changed(found["work"]),
        "promotes": promotes, "voice": voice, "keyword": kit["keyword"],
        "keyword_missing": missing, "captions": kit["captions"],
        "pinned_comment": kit["pinned_comment"], "assembled": kit["assembled"], "notes": notes,
        "badge": None if project.data.get("client") else signing.badge(plan.language, next(
            (item["url"] for item in online.values() if item.get("url")), "")),
        "platforms": [dict(
            made[name], id=name, name=platform["name"], upload=platform["upload"],
            steps=[dict(step, done=step["id"] in ticked.get(name, []))
                   for step in platforms.steps(name, known, language)],
            posted=online.get(name), buffer=seen(project.send(job, name)))
                      for name, platform in platforms.PLATFORMS.items()]}))


@operation(
    "mark_posted", "Note that a video is online",
    "Keep where and when the user posted a finished video, so that the kit, the series and the "
    "results know it. It is a note on this computer: nothing is posted or checked online. Only "
    "when the user said it is online. online false forgets the note.",
    takes(["project", "platform"], project=contracts.PROJECT, job=contracts.JOB,
          platform=PLATFORM, url=text("Its public address, if the user gave it.", maxLength=300),
          at=text("When: 2026-12-24, or with the time as 2026-12-24T18:30. Now when left out.",
                  pattern=r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?(Z|[+-]\d{2}:\d{2})?$"),
          online=contracts.flag("False: it is not, or no longer.", True)),
    gives(project=text(), posted=many(contracts.POSTED)), repeats=True)
def _mark_posted(app, call, given):
    found = _done(app, given)
    project, job = found["project"], found["work"]["job"]
    url = given.get("url", "").strip()
    if url and not platforms.belongs(given["platform"], url):
        raise ProjectError("url: expected an address of %s, starting with https://"
                           % platforms.PLATFORMS[given["platform"]]["name"])
    project.mark_posted(job, given["platform"], url, _moment(given.get("at")),
                        given.get("online", True))
    return Result({"project": project.id, "posted": project.data["posted"]})


def _moment(said: Optional[str]) -> str:
    """The user's date as the one form project.json keeps, never in the future."""
    if not said:
        return now()
    try:
        # Python 3.9 reads neither the Z nor a date without its time zone.
        moment = datetime.datetime.fromisoformat(said.replace("Z", "+00:00"))
    except ValueError:
        raise ProjectError("at: %r is not a date" % said)
    moment = moment.astimezone(datetime.timezone.utc)
    if moment > datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5):
        raise ProjectError("at: %s has not come yet" % said)
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")
