"""The long version and the translations. Registered beside the other operations."""

from __future__ import annotations

from typing import Any, Dict, List

from democut import contracts, draft as draft_module, lengths, redact, translate, versions
from democut.contracts import choice, gives, maybe, integer, number, takes, text
from democut.operations import Declined, Result, _WRITING, _json_of, failure, operation
from democut.project import ProjectError


@operation(
    "make_version", "Make a long or a translated version",
    "Make another version of a video, as a project of its own beside the first one. long: 60 to "
    "75 seconds, the problem, the proofs, the limit and a verdict left to the viewer; refused "
    "when there is not enough real material to show. translated: the same scenes with their words "
    "in another language. Without `words`, a translation comes back as `writing`: do it, then "
    "call again with `words`. Translating again gives that version a new revision.",
    takes(["project", "kind"], project=contracts.PROJECT,
          kind=choice(versions.KINDS, "long needs at least %d real proofs." % lengths.PROOFS),
          language=dict(contracts.LANGUAGE, description="Of the translation: en, fr, nl..."),
          words={"type": "object", "additionalProperties": {"type": "string"},
                 "description": "The translation: each key of `writing` with its new text."},
          name=text("Of the new project. Its product and what differs when left out.",
                    minLength=1, maxLength=80)),
    gives(project=maybe(text("The version's own id. null while it waits for its words.")),
          created={"type": "boolean", "description": "False when nothing was made, or when it was "
                                                     "there and has a new revision."},
          length=contracts.LENGTH, language=text(), revision=integer(),
          duration=maybe(number("Seconds, estimated.")), warnings=contracts.MESSAGES,
          notes=contracts.MESSAGES, next=text(), writing=_WRITING, optional=("writing",)))
def _make_version(app, call, given):
    source = app.store.open(given["project"])
    if given["kind"] == versions.LONG:
        wrong = [key for key in ("language", "words") if key in given]
        if wrong:
            raise ProjectError("%s: only for a translation. Make the long version, then translate "
                               "that one" % " and ".join(wrong))
        return _long(app, call, source, given)
    if "language" not in given:
        raise ProjectError("language: say which one to translate to")
    return _translated(app, call, source, given)


def _long(app, call, source, given):
    made = versions.long_draft(app.store, source)
    plan, said = made.plan, list(made.notes)
    author, summary, written = "draft", "long draft made from the inputs", False
    if call.can_sample:
        try:        # asked before anything is made: the call may have to start over
            reply = call.sample(draft_module.NARRATION_SYSTEM, draft_module.narration_request(
                source, plan, lengths.LONG), 3000)
            plan = draft_module.with_narration(plan, _json_of(reply))
            source.validate(plan)
            author, summary = call.author, "long draft, voice written by the client's model"
            written = True
        except (Declined, ValueError) as exc:
            plan = made.plan
            said.append("the voice your model wrote was not used, the documents' own sentences "
                        "were: %s" % failure(exc)["message"])
    done = versions.save(app.store, source, plan, author, summary, lengths.LONG,
                         given.get("name", ""), made.resolves)
    data = _told(done, said)
    if not written:
        data["writing"] = {"system": draft_module.NARRATION_SYSTEM,
                           "prompt": draft_module.narration_request(done.project, plan)}
        data["next"] = ("Write the words of the new project: `writing` has its scenes and the "
                        "source material. Put your sentences in its plan, then call set_plan on "
                        "it with the whole plan, and render a draft.")
    return Result(data)


def _translated(app, call, source, given):
    language, words, said = given["language"], given.get("words"), []  # type: Any, Any, List[str]
    if words is None:
        prompt = translate.request(source, language)
        if call.can_sample:
            try:
                words = translate.words_of(call.sample(translate.SYSTEM, prompt, 4000))
                translate.apply(source, language, words)
            except (Declined, ValueError) as exc:
                words = None
                said.append("the translation your model wrote was not used: %s"
                            % failure(exc)["message"])
        if words is None:
            return Result({
                "project": None, "created": False, "length": source.length(),
                "language": language, "revision": 0, "duration": None, "warnings": [],
                "notes": said, "writing": {"system": translate.SYSTEM, "prompt": prompt},
                "next": "Translate the lines of `writing`, then call make_version again with "
                        "them in `words`. Nothing was made yet."})
    return Result(translated(app.store, source, language, words, call.author,
                             given.get("name", "")))


def translated(store, source, language: str, words: Any, author: str, name: str = ""
               ) -> Dict[str, Any]:
    """Check the words and save the version: the same for an operation and for the Studio."""
    plan, said = translate.apply(source, language, words)
    return _told(versions.save(
        store, source, plan, author, "translated from %s" % source.id, source.length(), name),
        said)


def _told(done: versions.Made, said: List[str]) -> Dict[str, Any]:
    from democut.operations import _duration_note

    return {"project": done.project.id, "created": done.created,
            "length": done.project.length(), "language": versions.language_of(done.project),
            "revision": done.revision, "duration": round(done.checked.total_duration, 2),
            "warnings": [redact.text(item) for item in done.checked.editorial_warnings()],
            "notes": [redact.text(item) for item in
                      said + done.notes + _duration_note(done.checked)],
            "next": "Render a draft of the new project and watch it with the user."}
