"""The same video with several openings, to compare before posting one.

Registered beside the other operations; see :mod:`democut.operations`.
"""

from __future__ import annotations

from democut import contracts, openings
from democut import jobs as jobs_module
from democut.contracts import choice, flag, gives, many, takes, text
from democut.operations import Result, _follow, _next, operation
from democut.project import ProjectError

COMPARED = 3        # the opening on air and two others: more is a longer wait for less to learn
ADVICE = ("Post one version. The same video three times on one TikTok account is repeated "
          "content; Instagram's Trial Reels are made for such a test, where the account has "
          "them. With a few hundred views, a difference can be chance.")


def _planned(project):
    plan = project.plan()
    if not plan:
        raise ProjectError("there is no plan yet: draft_plan makes one", "not_found")
    return plan


@operation(
    "render_hooks", "Render the video with several openings",
    "Render the same video once per opening: the first scene of the plan, and its "
    "hook_variants. Everything after the opening is drawn once, so the second and third "
    "version cost much less than the first. Each is a render of its own, with its post texts "
    "and its check: follow them with job_status, show them to the user, then pick_hook with "
    "the one they choose. Needs hook_variants in the plan: write some with set_plan.",
    takes(["project"], project=contracts.PROJECT,
          hooks=many(text(), "Ids of the openings: the id of the first scene for the one on air, "
                             "and ids of hook_variants. The one on air and the first two others "
                             "when left out.", minItems=1, maxItems=7,
                     uniqueItems=True),
          quality=choice(("draft", "final"), "Drafts are enough to choose.", "draft"),
          engine=choice(("auto", "motion", "ffmpeg"), "As in render.", "auto"),
          qa=flag("Check each version. On by default for a final.", False),
          wait=flag("Answer only when all are over.", False)),
    gives(versions=many(gives(hook=text(), title=text(), job=contracts.WORK)),
          notes=contracts.MESSAGES, next=text()))
def _render_hooks(app, call, given):
    project = app.store.open(given["project"])
    plan = _planned(project)
    known = openings.names(plan)
    if len(known) < 2:
        raise ProjectError("the plan has one opening: add hook_variants with set_plan first")
    wanted = given.get("hooks") or known[:COMPARED]
    films = [openings.opened_by(plan, hook) for hook in wanted]
    for film in films:      # all of them before any starts: two versions of three help nobody
        project.validate(film)
    if len(app.jobs.active()) + len(wanted) > jobs_module.MAX_WAITING:
        raise ProjectError("too many renders are waiting for %d more" % len(wanted), "busy")
    works = [app.jobs.submit(project, given.get("quality", "draft"), given.get("engine", "auto"),
                             None, given.get("qa"), hook) for hook in wanted]
    if given.get("wait"):
        works = [_follow(app, call, work["job"], 3600.0, True) for work in works]
    return Result({
        "versions": [{"hook": hook, "job": work, "title": (
            film["scenes"][0].get("headline") or film["scenes"][0].get("title")
            or film["scenes"][0].get("voice") or "")}
            for hook, film, work in zip(wanted, films, works)],
        "notes": [ADVICE], "next": _next(works[-1])})


@operation(
    "pick_hook", "Choose the opening",
    "Put one of the plan's hook_variants on air. The old opening takes its place among the "
    "variants, so nothing is lost. The user chooses.",
    takes(["project", "hook"], project=contracts.PROJECT,
          hook=text("The id of one of the plan's hook_variants.")),
    gives(project=text(), revision={"type": "integer"}, title=text()))
def _pick_hook(app, call, given):
    project = app.store.open(given["project"])
    plan = openings.opened_by(_planned(project), given["hook"])
    number, _ = project.save_plan(plan, call.author, "another opening")
    first = plan["scenes"][0]
    return Result({"project": project.id, "revision": number,
                   "title": first.get("headline") or first.get("title") or ""})
