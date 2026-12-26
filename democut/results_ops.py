"""The notebook of results: figures the user copies, and what they say.

Registered beside the other operations; see :mod:`democut.operations`. Nothing
here reads a platform: DemoCut has no account on any of them.
"""

from __future__ import annotations

from democut import contracts, redact, results
from democut.contracts import choice, flag, gives, integer, many, maybe, number, takes, text
from democut.operations import Result, _done, operation
from democut.project import now
from democut.publish_ops import PLATFORM, _moment

MARK = choice(results.MARKS, "Which moment the figures speak of: a day or a week after posting.")
_COUNT = {"views": "Views, plays on Instagram.", "followers": "Followers gained by this video."}
FIGURE = {name: integer(_COUNT.get(name, ""), minimum=0, maximum=results.MOST)
          for name in results.COUNTS}
FIGURE["average_seconds"] = number("Average watch time in seconds, when the platform shows it.",
                                   minimum=0, maximum=results.MAX_WATCHED)
_RATE = "A share, from 0 to 1. null: the user did not copy what it needs."
READING = gives(mark=MARK, at=text("When they were read."), in_time={
    "type": "boolean", "description": "False: read too late or too early, left out of the "
                                      "comparisons."},
    reactions=maybe(number("Likes, comments, shares and saves for each view. " + _RATE)),
    watched=maybe(number("How much of the video was watched on average. Over 1 it was seen "
                         "again.")),
    **{name: maybe(dict(schema)) for name, schema in FIGURE.items()})
_NONE_YET = "null under %d videos." % results.ENOUGH


@operation(
    "log_result", "Note the figures of a post",
    "Keep the figures the user read on one of their posts, a day (24h) or a week (7d) after "
    "posting. Only figures the user gave: never guess, round or fetch one. The video must be "
    "marked as online, see mark_posted. The same moment given twice replaces the first; forget "
    "removes it. What the video was made of is read in its render.",
    takes(["project", "platform"], project=contracts.PROJECT, job=contracts.JOB,
          platform=PLATFORM, mark=dict(MARK, description=MARK["description"] + " Found from "
                                       "the date when left out."),
          at=text("When the user read them: 2026-12-24, or with the time as 2026-12-24T18:30. "
                  "Now when left out.",
                  pattern=r"^\d{4}-\d{2}-\d{2}(T\d{2}:\d{2}(:\d{2})?)?(Z|[+-]\d{2}:\d{2})?$"),
          forget=flag("Remove what was noted for that mark.", False), **FIGURE),
    gives(project=text(), job=text(), platform=PLATFORM, figures=many(READING),
          notes=contracts.MESSAGES), repeats=True)
def _log_result(app, call, given):
    given = dict(given, job=given.get("job") or _online(app, given))
    found = _done(app, given)
    project, job, platform = found["project"], found["work"]["job"], given["platform"]
    notes = []
    if given.get("forget"):
        results.forget(project, job, platform, given.get("mark") or "")
    else:
        reading = results.log(project, job, platform, {
            name: given[name] for name in results.FIGURES if name in given},
            _moment(given.get("at")), given.get("mark"))
        same = [item for item in project.data["results"]
                if (item["job"], item["platform"]) == (job, platform)]
        posted = next(item["at"] for item in project.data["posted"]
                      if (item["job"], item["platform"]) == (job, platform))
        notes = results.doubts(reading, posted, [item for item in same if item != reading])
    app.touched(project.id)
    kept = next(item for item in results.of(project, now())
                if (item["job"], item["platform"]) == (job, platform))
    return Result({"project": project.id, "job": job, "platform": platform,
                   "figures": kept["figures"], "notes": notes})


def _online(app, given):
    """The render that is online there: the latest one is often another."""
    there = [item["job"] for item in app.store.open(given["project"]).data.get("posted", [])
             if item["platform"] == given["platform"]]
    return there[-1] if there else None


@operation(
    "results_summary", "Read the notebook",
    "The user's own figures for every video they said is online, which ones are due today, and "
    "what looks, lengths, openings and voices compare to after a week, platform by platform. A "
    "group says nothing under %d videos: tell the user the count, never a conclusion. finding "
    "is a lead from few videos, not a proof: give its counts with it, and leave the decision to "
    "the user. decisions are theirs, take them into account when writing the next video."
    % results.ENOUGH,
    takes(), gives(
        posts=many(gives(
            project=text(), name=text(), job=text(), platform=PLATFORM, at=text(), url=text(),
            client={"type": "boolean", "description": "Made for a client: kept, not compared."},
            made_of={"type": "object", "description":
                     "seconds, hook, keyword, look, length, opening, shows, voice, series, "
                     "language. Empty when its render is gone."},
            due=maybe(dict(MARK, enum=list(results.MARKS) + [None],
                           description="The figures to read today.")),
            old={"type": "boolean", "description": "Its week is over."},
            figures=many(READING))),
        coverage=gives(posts=integer(), old=integer("Online for more than ten days."),
                       read=integer("Of those, with their week's figures.")),
        comparisons=many(gives(
            platform=PLATFORM, side=choice(results.SIDES, "What differs between the videos."),
            groups=many(gives(value=text(), videos=integer(), enough={"type": "boolean"},
                              views=maybe(number("Median after a week, " + _NONE_YET)),
                              reactions=maybe(number("Median, " + _NONE_YET)),
                              watched=maybe(number("Median, " + _NONE_YET)))),
            finding=maybe(gives(best=text("The group with the highest median."),
                                share=number("In how many of the pairs it was ahead of the "
                                             "others, from 0 to 1."),
                                clear={"type": "boolean", "description":
                                       "False: no clear difference, say so."},
                                videos=integer(), others=integer())))),
        decisions=many(gives(month=text("2026-12"), text=text("In the user's own words.")))),
    reads=True)
def _results_summary(app, call, given):
    found = results.posts(app.store, now())
    return Result(redact.deep({
        "posts": found, "coverage": results.coverage(found),
        "comparisons": results.compared(found),
        "decisions": results.decisions(app.store.root)}))
