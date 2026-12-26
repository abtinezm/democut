"""Several videos at once: a series with its numbers, and the line of their renders.

Registered beside the other operations; see :mod:`democut.operations`.
"""

from __future__ import annotations

from democut import contracts, episode, looks, renderqueue, series, signing
from democut import jobs as jobs_module
from democut import style as style_module
from democut.contracts import choice, flag, gives, integer, many, maybe, takes, text
from democut.operations import Result, _follow, operation
from democut.project import ID, ProjectError

SERIES = gives(
    id=text(), name=text(), language=maybe(text()), voice=maybe(text("Who speaks in all.")),
    client=maybe(text()), looks=choice((series.VARY, series.SAME), ""),
    episodes=many(gives(project=text(), name=text(), number=integer(), look=maybe(text()),
                        planned=contracts.PLANNED, revision=integer("0: no plan yet."),
                        posted={"type": "boolean"})))
_DATE = r"^\d{4}-\d{2}-\d{2}$"


@operation(
    "create_series", "Prepare a series",
    "Make several projects that belong together: one voice, one language, the same client, and "
    "a number on the picture, on the cover and in the texts. Each gets another look unless "
    "looks says same: viewers tire of one look sooner than of one voice. Name an existing "
    "series to add episodes to it. Then fill each project as usual (add_inputs, a plan) and "
    "hand them all to render_queue. days spreads them on the Studio's calendar, as a reminder.",
    takes(["episodes"],
          series=text("Add to this one. Leave it out to make a new one.", pattern=ID.pattern),
          name=text("Of a new series, as viewers read it.", minLength=1,
                    maxLength=episode.MAX_NAME),
          episodes=many(takes([], name=text("What this one is about.", minLength=1,
                                            maxLength=80),
                              goal=text("What its viewer should understand or do.",
                                        maxLength=2000),
                              project=text("An existing project to take in instead.",
                                           pattern=ID.pattern)),
                        "In order. A name for a new project, or the id of one there is.",
                        minItems=1, maxItems=series.AT_ONCE),
          like=text("A project of the user's whose voice, language, client and look a new "
                    "series takes.", pattern=ID.pattern),
          language=contracts.LANGUAGE,
          looks=choice((series.VARY, series.SAME), "For a new series.", series.VARY),
          days=many(choice(series.DAYS, ""), "The days the user posts on.", maxItems=7,
                    uniqueItems=True),
          start=text("The first day that may be used, as 2026-05-12. Tomorrow when left out.",
                     pattern=_DATE)),
    gives(series=SERIES, notes=contracts.MESSAGES, next=text()))
def _create_series(app, call, given):
    kept = series.Series(app.store.root)
    if ("series" in given) == ("name" in given):
        raise ProjectError("give name for a new series, or series to add to one")
    model = app.store.open(given["like"]) if "like" in given else None
    if "series" in given:
        if set(given) & {"like", "language", "looks"}:
            raise ProjectError("like, language and looks are decided when a series is made")
        record = kept.open(given["series"])
    else:
        record = None
    # Everything is read before anything is made: half a series helps nobody.
    asked = given["episodes"]
    taken = [app.store.open(item["project"]) if "project" in item else None for item in asked]
    problems = ["episodes[%d]: give name or project" % at for at, item in enumerate(asked)
                if "name" not in item and "project" not in item]
    problems += ["episodes[%d]: %s is already in a series" % (at, project.id)
                 for at, project in enumerate(taken) if project and series.of(project)]
    names = [project.id for project in taken if project]
    if len(set(names)) < len(names):
        problems.append("episodes: the same project twice")
    if problems:
        raise ProjectError(problems)
    before = series.episodes(app.store, record["id"]) if record else []
    dates = series.spread(
        given.get("days", ()), given.get("start"), len(asked),
        [project.data["planned"] for project in before if project.data.get("planned")]
    ) if given.get("days") or given.get("start") else [None] * len(asked)
    if record is None:
        record = kept.create(
            given["name"], looks=given.get("looks", series.VARY),
            language=given.get("language") or (model.data.get("language") if model else None),
            voice=series.voice_of(model) if model else {},
            client=model.data.get("client") if model else None,
            signing={key: model.data[key] for key in signing.DEFAULT if key in model.data}
            if model else {},
            style=dict(model.data["style"]) if model else {})
    notes = []
    last = max([project.data["series"]["number"] for project in before] or [0])
    if last + len(asked) > episode.MAX_NUMBER:
        raise ProjectError("a series holds %d episodes at most" % episode.MAX_NUMBER)
    for at, (item, project, planned) in enumerate(zip(asked, taken, dates)):
        number = last + at + 1
        fresh = project is None
        if fresh:
            project = app.store.create(item["name"], record["language"], item.get("goal", ""))
            if record.get("signing"):
                project.set_signature(record["signing"])
            if record["client"]:
                project.set_client(record["client"])
        with project.editing() as data:
            data["series"] = {"id": record["id"], "number": number}
            if planned:
                data["planned"] = planned
        if fresh or not project.data["style"].get("look"):
            style = dict(record["style"])
            if record["looks"] == series.VARY:
                style = {key: value for key, value in style.items() if key in looks.PORTABLE}
                style["look"] = series.next_look(record["style"].get("look"), number - 1)
            if style:
                notes += project.set_style(style_module.merge(project.data["style"], style))
        else:
            project._refresh_quietly()
        app.touched(project.id)
    if not record["voice"]:
        notes.append("this series has no voice of its own yet: each episode takes the automatic "
                     "one, or the one its plan names. like copies the voice of a project")
    return Result({"series": series.view(app.store, record), "notes": notes, "next":
                   "for each project: add_inputs, then draft_plan or set_plan. Then "
                   "render_queue with series %s" % record["id"]})


ENTRY = gives(project=text(), name=text(), quality=choice(("draft", "final"), ""),
              state=choice(jobs_module.STATES, ""), job=maybe(contracts.WORK),
              error=maybe(text()))


@operation(
    "render_queue", "Render one after another",
    "Render several projects in a row, a whole series or the ids in projects, in that order. "
    "Of a series, what has a final of its present plan already, or is posted, is left out. "
    "Without either, show the queue and start again what was cut short when DemoCut or the "
    "computer stopped. The queue outlives the program: the Studio takes it up again when it "
    "opens. cancel_job stops one, stop stops all.",
    takes([], projects=many(text(pattern=ID.pattern), "In the order to render them.", minItems=1,
                            maxItems=jobs_module.MAX_WAITING, uniqueItems=True),
          series=text("Every episode that still needs it.", pattern=ID.pattern),
          quality=choice(("draft", "final"), "", "final"),
          engine=choice(("auto", "motion", "ffmpeg"), "As in render.", "auto"),
          stop=flag("Cancel everything that waits or runs in the queue.", False),
          wait=flag("Answer only when all are over.", False)),
    gives(queue=many(ENTRY), notes=contracts.MESSAGES, next=text()), destroys=True)
def _render_queue(app, call, given):
    queue, notes = app.queue, []
    if given.get("stop"):
        if "projects" in given or "series" in given:
            raise ProjectError("stop is for the whole queue: cancel_job stops one render")
        notes.append("%d stopped" % queue.stop())
        return Result({"queue": queue.view(), "notes": notes, "next": "nothing is waiting"})
    if "projects" in given and "series" in given:
        raise ProjectError("give projects or series, not both")
    projects = [app.store.open(name) for name in given.get("projects", [])]
    quality = given.get("quality", "final")
    if "series" in given:
        series.Series(app.store.root).open(given["series"])
        for project in series.episodes(app.store, given["series"]):
            if project.data.get("posted"):
                notes.append("%s is posted already: left out" % project.id)
            elif quality == "final" and renderqueue.finished(queue, project, project.episode()):
                notes.append("%s has a final of this plan already: left out" % project.id)
            else:
                projects.append(project)
    ready = [project for project in projects if project.data["revision"]]
    notes += ["%s has no plan yet: left out" % project.id for project in projects
              if project not in ready]
    if projects and not ready:
        raise ProjectError(notes)
    if ready:
        queue.add([project.id for project in ready], quality, given.get("engine", "auto"))
    again = queue.go_on()
    notes += ["%s was cut short: started again" % name for name in again]
    if given.get("wait"):
        for entry in queue.view():
            if entry["job"] and entry["state"] in jobs_module.ACTIVE:
                _follow(app, call, entry["job"]["job"], 6 * 3600.0, True)
    seen = queue.view()
    left = [entry for entry in seen if entry["state"] in jobs_module.ACTIVE and entry["job"]]
    return Result({"queue": seen, "notes": notes, "next": (
        "job_status with job %s and wait_seconds 40, then render_queue again for the whole line"
        % left[0]["job"]["job"]) if left else "get_outputs for each one that is done"})
