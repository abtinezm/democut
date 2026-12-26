"""What goes in and out of every operation, as JSON Schemas.

One description for three readers: MCP clients get it from ``tools/list``,
automation tools from ``openapi.json``, and :mod:`democut.operations` checks the
arguments against it. Inputs are closed (a misspelt argument is an error, not a
silence); outputs are open, so a field can be added without breaking a client.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

from democut import endcard, jobs, lengths, plan_schema, platforms, qa, style
from democut.project import ID, MAX_COMMENT_CHARS


def text(description: str = "", **more) -> Dict[str, Any]:
    return dict({"type": "string"}, **dict({"description": description} if description else {},
                                           **more))


def number(description: str = "", **more) -> Dict[str, Any]:
    return dict(text(description, **more), type="number")


def integer(description: str = "", **more) -> Dict[str, Any]:
    return dict(text(description, **more), type="integer")


def flag(description: str, default: bool) -> Dict[str, Any]:
    return {"type": "boolean", "description": description, "default": default}


def choice(values: Sequence[str], description: str, default: Optional[str] = None
           ) -> Dict[str, Any]:
    built = {"type": "string", "enum": list(values), "description": description}
    if default is not None:
        built["default"] = default
    return built


def many(items: Dict[str, Any], description: str = "", **more) -> Dict[str, Any]:
    return dict(text(description, items=items, **more), type="array")


def maybe(schema: Dict[str, Any]) -> Dict[str, Any]:
    return dict(schema, type=[schema["type"], "null"])


def takes(required: Sequence[str] = (), **properties) -> Dict[str, Any]:
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


def gives(**properties) -> Dict[str, Any]:
    """Every property is always there, unless its name is in ``optional``."""
    optional = properties.pop("optional", ())
    return {"type": "object", "properties": properties,
            "required": [name for name in properties if name not in optional]}


# --------------------------------------------------------------------------
# Arguments several operations share
# --------------------------------------------------------------------------

PROJECT = text("The project's id, as create_project and list_projects give it.",
               pattern=ID.pattern)
JOB = text("A render's id, as render gives it, such as my-app.r2.",
           pattern=r"^[a-z0-9][a-z0-9_-]*\.r\d+$")
MOMENTS = many({"type": "number", "minimum": 0}, "Seconds.", maxItems=8)
RECT = takes(["x", "y", "w", "h"], **{key: {"type": "number", "minimum": 0}
                                       for key in ("x", "y", "w", "h")})
LANGUAGE = text("Two letters: en, fr...", pattern="^[a-z]{2}(-[A-Za-z]{2})?$")
STYLE = plan_schema.style_schema()
COMMENT = text("In the user's own words: 'more punchy', 'no emoji', 'show the export "
               "button', 'plus court'.", minLength=1, maxLength=MAX_COMMENT_CHARS)
# elevenlabs is missing on purpose: it is billed, so only a person starts it.
VOICES = ("auto", "pocket", "kyutai-mlx", "recorded", "say", "sapi", "none")

# --------------------------------------------------------------------------
# Results several operations share
# --------------------------------------------------------------------------

_NUMBER_OR_NULL = {"type": ["number", "null"]}
_STRINGS = many(text())
MESSAGES = many(text(), "What to know about this result, in plain words.")
PICTURES = many(gives(file=text("Path inside the project."), caption=text()),
                "The pictures that come with this answer. Over HTTP, read each one at "
                "/api/projects/{project}/files/{file}.")

BOX = gives(x=integer(), y=integer(), w=integer(), h=integer())
GESTURES = many(gives(at=number("Seconds into the recording."), do=text(), what=text(),
                      box=BOX, optional=("box",)),
                "What was done on a filmed page, and where, in the recording's pixels: ready for a "
                "scene's in, out and focus.")

INPUT = gives(
    id=text("How a plan names this input."),
    kind=choice(("image", "video", "gif", "audio", "text", "markdown", "repo"),
                "Found in the content, whatever the file is called."),
    name=text(), bytes=integer(), added=text(),
    mode=choice(("copy", "reference"), "Is the file in the project, or left where it is?"),
    media=gives(width={"type": ["integer", "null"]}, height={"type": ["integer", "null"]},
                duration=number("Seconds, 0 for an image."), fps=_NUMBER_OR_NULL,
                codec={"type": ["string", "null"]}, has_audio={"type": "boolean"}),
    metadata={"type": "object", "description": "What a repo says of itself: name, version, "
                                                "commands."},
    media_found=many(text(), "Pictures and recordings seen in a repo. add_inputs takes them "
                             "as <input id>/<path>."),
    url=text(), credit=text("The line its licence asks to keep: it goes to the post by itself."),
    seen_on=text("The day this picture of a web page was taken."), gestures=GESTURES,
    file=text("Path inside the project."), files=_STRINGS,
    optional=("media", "metadata", "media_found", "url", "credit", "seen_on", "gestures", "file", "files"))

NOTE = gives(
    id=text(), text=text(), scene={"type": ["string", "null"]},
    status=choice(("open", "done"), "open: something is left for whoever writes the plan."),
    at=text(), applied=many(text(), "What DemoCut did about it at once."),
    to_do=many(text(), "What it could not settle by itself: change the plan, then name this "
                       "comment in set_plan's resolves."),
    revision=integer(),
    by=text("Who said it, when it came back from a review page."),
    moment=number("Seconds into that render."), job=text("The render it is about."),
    optional=("revision", "by", "moment", "job"))

LOOK = {"type": "object", "properties": STYLE["properties"],
        "required": ["look", "energy", "stickers"],
        "description": "The look and every knob it has, defaults included."}

SHADES = gives(ground=text("#RRGGBB"), accent=text("#RRGGBB"))

REVIEW = gives(job=text("The render that was looked at."), by=text(),
               decision=choice(("approved", "changes"), ""), at=text(),
               notes=integer("How many comments came with it."))

PROMOTES = {
    "type": ["string", "null"], "enum": list(platforms.PROMOTES) + [None],
    "description": "What the video advertises: nothing, the user's own product or service, or "
                   "something somebody paid or gave for. null: nobody said yet. Only the user "
                   "knows; own and paid put the legal mention first in every text."}
SIGNATURE = choice(endcard.SIGNATURES, "Whose mark ends the video: DemoCut's, nobody's "
                                       "(neutral), or the client's or the user's own brand.")
LINK = maybe(text("Where the end card sends people, like acme.com. null: « Lien en bio ». Empty: "
                  "no such line. A brand shows its own link instead.", maxLength=endcard.MAX_LINK))
SIGNING = gives(signature=SIGNATURE, credit={
    "type": "boolean", "description": "Whether the post texts say the demo was made with DemoCut."},
    link=LINK)
POSTED = gives(job=text(), platform=choice(tuple(platforms.PLATFORMS), ""), at=text(),
               url=text("Empty when the user gave none."))

REVISION = gives(number=integer(), at=text(), author=text(), summary=text(), scenes=integer())

WORK = gives(
    job=text(), project=text(),
    state=choice(jobs.STATES, "queued and running are not over yet."),
    progress=number("From 0 to 1.", minimum=0, maximum=1), message=text(),
    quality=choice(("draft", "final"), ""), engine=choice(("motion", "ffmpeg"), ""),
    revision=integer("Which plan it renders."), created=text(),
    started={"type": ["string", "null"]}, finished={"type": ["string", "null"]},
    seconds=_NUMBER_OR_NULL, error={"type": ["string", "null"]},
    warnings=_STRINGS, duration=_NUMBER_OR_NULL,
    qa={"type": ["string", "null"], "enum": [qa.PASS, qa.REVIEW, qa.FAIL, None]},
    hook={"type": ["string", "null"], "description": "Which opening it has, when render_hooks "
                                                     "made it."}, optional=("hook",))

OUTPUT = gives(job=text(), folder=text(), quality=text(), engine=text(), revision=integer(),
               at=text(), state=text(), hook=text("Which opening this version has, when "
                                                  "render_hooks made it."),
               optional=("state", "hook"))

PLANNED = {"type": ["string", "null"], "pattern": r"^\d{4}-\d{2}-\d{2}$",
           "description": "The day the user means to post it, as 2026-05-12. A reminder on the "
                          "Studio's calendar: DemoCut posts nothing."}
SERIES = {"type": ["object", "null"], "required": ["id", "number"],
          "properties": {"id": text(), "number": integer()},
          "description": "The series it is an episode of."}

LENGTH = choice(lengths.NAMES, "short: 20 to 35 seconds. long: 60 to 75, for a subject with "
                               "enough to show.")
VERSION_OF = {"type": ["object", "null"], "required": ["project", "name"],
              "properties": {"project": text("The project it was made from."),
                             "name": text("What that one was called then: the product.")},
              "description": "Set on a long or a translated version of another project."}

HIGHLIGHT = {
    "type": ["object", "null"], "required": ["input"], "additionalProperties": False,
    "properties": {"input": text("The id of a picture or of a recording."),
                   "at": {"type": ["number", "null"], "minimum": 0,
                          "description": "Seconds into a recording."}},
    "description": "The money shot: the moment the user wants people to see first."}

VIEW = gives(
    id=text(), name=text(), language={"type": ["string", "null"]}, goal=text(),
    highlight=HIGHLIGHT,
    client=text("The client this video is made for, null for the user's own.",
                type=["string", "null"]),
    signing=SIGNING, reviews=many(REVIEW, "What came back from the review pages, the latest last."),
    promotes=PROMOTES, posted=many(POSTED, "Where the user said it is online."),
    series=SERIES, episode={"type": ["object", "null"], "description":
                            "What the picture and the texts say of it."}, planned=PLANNED,
    length=LENGTH, version_of=VERSION_OF,
    created=text(), updated=text(), folder=text("Shown with ~ for the home folder."),
    inputs=many(INPUT), style=LOOK, style_chosen=many(text(), "The knobs somebody set."),
    shades=SHADES,
    comments=many(NOTE), revision=integer("The current plan, 0 before the first."),
    revisions=many(REVISION), outputs=many(OUTPUT))

NEW = dict(VIEW, properties=dict(VIEW["properties"], notes=MESSAGES),
           required=VIEW["required"] + ["notes"])

PLAN = {"type": "object", "description": "An edit plan. get_plan_schema describes it."}
SAVED = {
    "project": text(), "revision": integer("The number of this plan."),
    "duration": number("Seconds, estimated from the words until they are spoken."),
    "warnings": many(text(), "Editorial advice. The plan renders all the same."),
    "removed": many(text(), "What a standing comment such as 'no emoji' took out."),
}  # type: Dict[str, Any]

QA = gives(job=text(), project=text(),
           status=choice((qa.PASS, qa.REVIEW, qa.FAIL), "needs_review: a person must look."),
           checks=many(gives(name=text(), status=text(), detail=text())),
           pictures=PICTURES)


def names(schema: Dict[str, Any]) -> List[str]:
    return list(schema["properties"])
