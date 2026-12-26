"""Sending a finished video to the user's own Buffer, once a person said yes.

Registered beside the other operations; see :mod:`democut.operations`. The yes is
given in the Studio and nowhere else (:func:`confirm`, a route MCP does not have):
it holds for one video, one account, one text, and for an hour.

What became of a send, in project.json:

    confirmed    a person said yes, nothing left yet
    sending      the request is on its way
    sent         Buffer has it, and it is never sent again without a new yes
    unsure       the answer was lost: Buffer is asked before anything else
    absent       Buffer has no trace of it: a new yes is needed
"""

from __future__ import annotations

import datetime
import hashlib
import json
import uuid
from typing import Any, Dict, List, Optional

from democut import activity, buffer, contracts, endcard, operations, platforms, publish_ops
from democut import qa, web_assets
from democut.contracts import choice, gives, integer, many, maybe, takes, text
from democut.operations import Result, _done, _json, operation
from democut.plan import EditPlan
from democut.project import ProjectError, now
from democut.publish_ops import ABSENT, CONFIRMED, SENDING, SENT, UNSURE, seen

YES_LASTS = datetime.timedelta(hours=1)
SENDING_LASTS = datetime.timedelta(minutes=15)      # longer, and whoever sent it is gone
ASSET_LASTS = datetime.timedelta(days=1)            # Buffer keeps an unused one for seven
SOONEST, LATEST = datetime.timedelta(minutes=10), datetime.timedelta(days=365)

CHANNEL = gives(id=text(), name=text(), reminders_only={
    "type": "boolean", "description": "A personal Instagram account: a reminder is all it takes."})
WHAT = dict(
    project=contracts.PROJECT, job=contracts.JOB, platform=publish_ops.PLATFORM,
    channel=text("Which of the user's accounts, as this operation lists them. The only one when "
                 "left out."),
    mode=choice(buffer.MODES, "draft: it waits in Buffer. reminder: the user's phone rings at "
                              "that time and they post it by hand.", buffer.DRAFT),
    at=text("When the reminder rings, with its time zone: 2027-01-08T18:30+01:00.",
            maxLength=40),
    caption=integer("Which of the three captions.", minimum=1, maximum=3, default=1),
    keep_mark=contracts.flag("Send it even though DemoCut's own card ends the video. The user "
                             "decides.", False))


def _utc(moment: datetime.datetime) -> str:
    return moment.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _age(said: str) -> datetime.timedelta:
    return datetime.datetime.now(datetime.timezone.utc) - datetime.datetime.strptime(
        said, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def _due(said: Optional[str]) -> str:
    try:
        moment = datetime.datetime.fromisoformat((said or "").replace("Z", "+00:00"))
    except ValueError:
        raise ProjectError("at: expected a date and a time, as 2027-01-08T18:30+01:00")
    ahead = moment.astimezone(datetime.timezone.utc) - datetime.datetime.now(datetime.timezone.utc)
    if not SOONEST <= ahead <= LATEST:
        raise ProjectError("at: a reminder is set between ten minutes and a year ahead")
    return _utc(moment)


def _sum(path) -> str:
    kept = hashlib.sha256()
    with path.open("rb") as file:
        for part in iter(lambda: file.read(1 << 20), b""):
            kept.update(part)
    return kept.hexdigest()


def _labels(platform: str, steps: List[Dict[str, Any]], reminder: bool) -> List[str]:
    """The boxes Buffer ticks for the user. A reminder does not carry TikTok's two."""
    found = [step["id"] for step in steps if step["id"] == "ai"
             and (step["need"] == platforms.MUST or step["done"])]
    if platform == "tiktok" and not reminder:
        found += [step["id"] for step in steps if step["id"] in ("brand", "paid")]
    return found


def prepare(app, given: Dict[str, Any]) -> Dict[str, Any]:
    """What would be sent, and everything that stands in the way. Sends nothing."""
    found = _done(app, given)
    project, folder, job = found["project"], found["folder"], found["work"]["job"]
    platform, mode = given["platform"], given.get("mode", buffer.DRAFT)
    due = _due(given.get("at")) if mode == buffer.REMINDER else None
    kit = operations.run(app, "publishing_kit", {
        "project": project.id, "job": job, "caption": given.get("caption", 1)}).data
    words = next(item for item in kit["platforms"] if item["id"] == platform)
    plan = EditPlan(_json(folder / "edit-plan.json"), base_dir=str(project.folder / "plan"))
    blocked = []        # type: List[Dict[str, str]]

    def stop(identifier: str, said: str) -> None:
        blocked.append({"id": identifier, "text": said})

    if kit["promotes"] is None:
        stop("promotes", "say first what the video promotes: the legal mention depends on it")
    if any(step["id"] == "approval" for step in words["steps"]):
        stop("approval", "the client has not approved this version yet")
    if endcard.branded(plan) and not given.get("keep_mark"):
        stop("signature", "DemoCut's own card ends this video: render it with a neutral ending, "
                          "or say that the card may stay")
    if found["work"].get("qa") == qa.FAIL:
        stop("qa", "the quality check failed on this video: render it again")
    if len(words["text"]) > platforms.PLATFORMS[platform]["limit"]:
        stop("long", "the text is too long for %s" % words["name"])

    channels, channel = [], None    # type: List[Dict[str, Any]], Optional[Dict[str, Any]]
    connected = False
    if web_assets.offline():
        stop("offline", "Buffer needs the network: drop --offline or DEMOCUT_OFFLINE")
    elif not buffer.key():
        stop("key", "no Buffer key yet: the user gives it in the Studio")
    else:
        try:
            channels = [item for item in buffer.Account().channels()
                        if item["service"] == buffer.SERVICES[platform]]
            connected = True
        except buffer.BufferProblem as problem:
            stop("buffer", str(problem))
    if connected:
        wanted = given.get("channel")
        channel = next((item for item in channels if item["id"] == wanted), None) if wanted \
            else channels[0] if len(channels) == 1 else None
        if not channels:
            stop("channel", "no %s account is connected to this Buffer" % words["name"])
        elif not channel:
            stop("choose", "choose one of the %d accounts" % len(channels))
        elif channel["closed"]:
            stop("closed", "Buffer lost its access to %s: connect it again there"
                 % channel["name"])
        elif mode == buffer.REMINDER and not channel["phone"]:
            stop("phone", "no phone has Buffer's app with its notifications on: the reminder "
                          "would ring nowhere")

    by_buffer = _labels(platform, words["steps"], mode == buffer.REMINDER or bool(
        channel and buffer.only_reminds(channel)))
    payload = buffer.post(platform, channel, words, mode, due, by_buffer) if channel else None
    notes = list(kit["notes"])
    if kit["cut_changed"]:
        notes.append("the scenes changed since this video was made")
    if found["work"]["quality"] == "draft":
        notes.append("this video is a draft render, not the final one")
    confirmation = hashlib.sha256(json.dumps(
        [payload, channel["organization"], _sum(folder / "final.mp4")], sort_keys=True)
        .encode("utf-8")).hexdigest() if payload and not blocked else ""
    return {"found": found, "payload": payload, "channel": channel, "seen": {
        "project": project.id, "job": job, "platform": platform, "mode": mode, "due": due,
        "connected": connected, "ready": not blocked, "blocked": blocked,
        "channels": [{"id": item["id"], "name": item["name"],
                      "reminders_only": buffer.only_reminds(item)} for item in channels],
        "channel": channel["id"] if channel else None,
        "title": words["title"], "text": words["text"], "video": kit["video"],
        "labels": by_buffer, "by_hand": [step for step in words["steps"] if step["id"]
                                         not in by_buffer + ["approval", "sort"]],
        "notes": notes, "send": seen(project.send(job, platform)),
        "confirmation": confirmation}}


@operation(
    "prepare_post", "Prepare a send to Buffer",
    "Show what a finished video would look like in the user's own Buffer account, as a draft or "
    "as a reminder on their phone: account, text, labels, what stays to tick by hand, and what "
    "stands in the way. It sends nothing. Only for somebody who uses Buffer and gave its key in "
    "the Studio; publishing_kit is the usual way. Then the user reads it and says yes in the "
    "Studio, on the Post tab: you cannot do that for them.",
    takes(["project", "platform"], **WHAT),
    gives(project=text(), job=text(), platform=publish_ops.PLATFORM,
          mode=choice(buffer.MODES, ""), due={"type": ["string", "null"]},
          connected={"type": "boolean", "description": "Buffer answered with this key."},
          ready={"type": "boolean", "description": "Nothing stands in the way."},
          blocked=many(gives(id=text(), text=text()), "What to settle first."),
          channels=many(CHANNEL, "The user's accounts for that platform."),
          channel={"type": ["string", "null"], "description": "The one it would go to."},
          title=text("Empty where there is none."), text=text(), video=text(),
          labels=many(choice(("ai", "brand", "paid"), ""), "What Buffer declares by itself."),
          by_hand=many(publish_ops.STEP, "What stays to do when posting."),
          notes=contracts.MESSAGES, send=maybe(publish_ops.SEND),
          confirmation=text("What the Studio confirms: these exact contents.")),
    reads=True, outside=True)
def _prepare_post(app, call, given):
    return Result(prepare(app, given)["seen"])


def confirm(app, given: Dict[str, Any]) -> Dict[str, Any]:
    """A person said yes to what they were shown. Only the Studio's page calls this."""
    shown = {key: value for key, value in given.items() if key not in ("confirmation", "again")}
    ready = prepare(app, shown)
    if not ready["seen"]["ready"]:
        raise ProjectError([item["text"] for item in ready["seen"]["blocked"]])
    if ready["seen"]["confirmation"] != given["confirmation"]:
        raise ProjectError("it changed since it was shown: read it again", "conflict")
    project, job = ready["found"]["project"], ready["found"]["work"]["job"]
    with project.editing():
        before = project.send(job, given["platform"])
        state = before["state"] if before else ""
        if state in (SENDING, UNSURE):
            raise ProjectError("nobody knows yet whether the last send arrived: look for it in "
                               "Buffer first", "conflict")
        if state == SENT and not given.get("again"):
            raise ProjectError("this video is already in Buffer for that platform", "conflict")
        channel = ready["channel"]
        kept = {"job": job, "platform": given["platform"], "state": CONFIRMED, "at": now(),
                "mode": ready["seen"]["mode"], "due": ready["seen"]["due"],
                "channel": channel["name"], "organization": channel["organization"],
                "payload": ready["payload"], "sum": _sum(ready["found"]["folder"] / "final.mp4"),
                "yes": uuid.uuid4().hex, "earlier": (before["earlier"] + [
                    before.get("post")])[-20:] if before else []}
        _put(project, kept)
    return seen(kept)


def _put(project, record: Dict[str, Any]) -> None:
    """Inside ``project.editing()``."""
    project.data["sends"] = [item for item in project.data.get("sends", []) if (
        item["job"], item["platform"]) != (record["job"], record["platform"])] + [record]


def _mark(project, record: Dict[str, Any], **changes) -> Dict[str, Any]:
    """Note how far that send went, unless the user said another yes since."""
    with project.editing():
        kept = project.send(record["job"], record["platform"])
        if kept["yes"] != record["yes"]:
            return dict(record, **changes)
        kept = dict(kept, **changes)
        _put(project, kept)
    return kept


def _claim(project, record: Dict[str, Any]) -> Dict[str, Any]:
    """Just before the post is made: a slow upload may have been given up for lost."""
    with project.editing():
        kept = project.send(record["job"], record["platform"])
        if (kept["yes"], kept["state"]) != (record["yes"], SENDING):
            raise ProjectError("another send took over: nothing was made by this one", "conflict")
        kept = dict(kept, at=now())
        _put(project, kept)
    return kept


@operation(
    "send_post", "Send a confirmed video to Buffer",
    "Put a video in the user's own Buffer account as the draft or the reminder they said yes to "
    "in the Studio. Refused without that yes, given there within the hour: never ask the user "
    "for a code or a word instead. It publishes nothing. Calling it twice sends once. When an "
    "answer was lost, calling it again looks for the post in Buffer and sends nothing.",
    takes(["project", "platform"], project=contracts.PROJECT, job=contracts.JOB,
          platform=publish_ops.PLATFORM),
    gives(project=text(), job=text(), platform=publish_ops.PLATFORM, send=publish_ops.SEND,
          new={"type": "boolean", "description": "False: it was there already, or it is not "
                                                 "there."},
          notes=contracts.MESSAGES), repeats=True, outside=True)
def _send_post(app, call, given):
    found = _done(app, given)
    project, job, platform = found["project"], found["work"]["job"], given["platform"]
    with project.editing():
        record = project.send(job, platform)
        state = record["state"] if record else ""
        if state == SENDING and _age(record["at"]) > SENDING_LASTS:
            state = UNSURE
        if state == SENDING:
            raise ProjectError("it is on its way to Buffer: wait for it", "conflict")
        if state in ("", ABSENT) or (state == CONFIRMED and _age(record["at"]) > YES_LASTS):
            raise ProjectError("the user has not said yes to this send: it is done in the "
                               "Studio, on the Post tab of this video", "conflict")
        if state == CONFIRMED:
            record = dict(record, state=SENDING, at=now(), error="")
            _put(project, record)

    def answer(kept: Dict[str, Any], new: bool, *notes: str) -> Result:
        return Result({"project": project.id, "job": job, "platform": platform,
                       "send": seen(kept), "new": new, "notes": list(notes)})

    if state == SENT:
        return answer(record, False, "it was already in Buffer: nothing was sent again")
    if state == UNSURE:
        return answer(*_look(project, record))
    try:
        account = buffer.Account()
        payload = dict(record["payload"])
        if payload.get("dueAt"):
            _due(payload["dueAt"])
        record = _stored(account, project, record, found["folder"] / "final.mp4")
        payload["assets"] = [{"video": {"id": record["asset"]["id"]}}]
        activity.stage(0.9, 1.0, "making the post in Buffer")
    except BaseException as error:
        # Nothing was made there: the yes still holds.
        said = str(error) if isinstance(error, (buffer.BufferProblem, ProjectError)) else ""
        _mark(project, record, state=CONFIRMED, error=said)
        if isinstance(error, buffer.BufferProblem):
            raise ProjectError(said, "failed")
        raise
    record = _claim(project, record)
    try:
        # From here on, only an answer says whether the post exists.
        made = account.create(payload)
    except buffer.Unsure:
        return answer(*_look(project, _mark(project, record, state=UNSURE)))
    except buffer.BufferProblem as problem:
        _mark(project, record, state=CONFIRMED, error=str(problem), asset=None)
        raise ProjectError(str(problem), "failed")
    except BaseException:
        _mark(project, record, state=UNSURE)
        raise
    return answer(_mark(project, record, state=SENT, post=made["id"], at=now()), True)


def _stored(account, project, record: Dict[str, Any], video) -> Dict[str, Any]:
    """The video in Buffer's store, the one another platform's send put there when it can."""
    if _sum(video) != record["sum"]:
        raise ProjectError("the video changed since the user said yes: confirm it again",
                           "conflict")
    for item in project.data.get("sends", []):
        asset = item.get("asset")
        if asset and (item["sum"], item["organization"]) == (
                record["sum"], record["organization"]) and _age(asset["at"]) < ASSET_LASTS:
            return dict(record, asset=asset)
    activity.stage(0.02, 0.9, "sending the video to Buffer")
    asset = {"id": account.upload(video, record["organization"], record["job"] + ".mp4"),
             "at": now()}
    return _mark(project, record, asset=asset)


def _look(project, record: Dict[str, Any]):
    """Ask Buffer whether the post is there. Never makes it a second time."""
    payload = record["payload"]
    known = record["earlier"] + [item.get("post") for item in project.data.get("sends", [])]
    since = _utc(datetime.datetime.now(datetime.timezone.utc) - _age(record["at"])
                 - datetime.timedelta(minutes=2))
    try:
        there = buffer.Account().find(record["organization"], payload["channelId"],
                                      payload["text"], since, exclude=known)
    except buffer.BufferProblem as problem:
        return _mark(project, record, state=UNSURE, error=str(problem)), False, \
            "nobody knows yet whether it arrived: call this again later"
    if there and there["id"] not in known:
        return _mark(project, record, state=SENT, post=there["id"], error=""), True, \
            "the answer was lost, and the post is there"
    # A list can lag behind what was just made: only later does an absence say something.
    if _age(record["at"]) < datetime.timedelta(minutes=2):
        return _mark(project, record, state=UNSURE), False, \
            "the answer was lost and Buffer does not show it yet: look again in two minutes"
    return _mark(project, record, state=ABSENT), False, \
        "Buffer has no trace of it: the user can confirm it again in the Studio"
