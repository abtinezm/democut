"""post.md: everything to paste around the video, and nothing published.

Three captions to choose from, five hashtags, a comment to pin, and the credits
the licences ask for. An author writes the first three in the plan's ``post``
object. Without it they are assembled from sentences the plan already holds: a
renderer has no business inventing a claim about somebody's product.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from democut import endcard, signing
from democut import platform_support as plat
from democut import platforms

CAPTIONS, HASHTAGS = 3, 5

DEFAULT_HASHTAGS = {
    "fr": ["#demo", "#dev", "#tech", "#logiciel", "#tutoriel"],
    "en": ["#demo", "#dev", "#tech", "#software", "#tutorial"],
}

WORDS = {
    "fr": {
        "question": "Tu le testerais sur quoi en premier ? Dis-le en réponse.",
        "voice": "Voix",
        "music": "Musique",
        "pictures": "Images",
    },
    "en": {
        "question": "What would you try it on first? Tell me in a reply.",
        "voice": "Voice",
        "music": "Music",
        "pictures": "Pictures",
    },
}


def parse(raw, problems: List[str]) -> Dict:
    """The plan's optional ``post`` object, checked like the rest of the plan."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        problems.append("post: expected an object")
        return {}
    kept = {}
    for key, count in (("captions", CAPTIONS), ("hashtags", HASHTAGS)):
        value = raw.get(key)
        if value is None:
            continue
        if (not isinstance(value, list) or len(value) != count
                or not all(isinstance(item, str) and item.strip() for item in value)):
            problems.append("post.%s: expected a list of %d strings" % (key, count))
            continue
        kept[key] = [item.strip() for item in value]
    for tag in kept.get("hashtags", []):
        if not tag.startswith("#") or not tag[1:].replace("_", "").isalnum():
            problems.append("post.hashtags: %r is not a hashtag" % tag)
    comment = raw.get("pinned_comment")
    if comment is not None:
        if not isinstance(comment, str) or not comment.strip():
            problems.append("post.pinned_comment: expected a string")
        else:
            kept["pinned_comment"] = comment.strip()
    promotes = raw.get("promotes")
    if promotes is not None:
        if promotes not in platforms.PROMOTES:
            problems.append("post.promotes: expected one of %s" % ", ".join(platforms.PROMOTES))
        else:
            kept["promotes"] = promotes
    credit = raw.get("credit", False)
    if not isinstance(credit, bool):
        problems.append("post.credit: expected true or false")
    elif credit:
        kept["credit"] = True
    owed = raw.get("credits")
    if owed is not None:
        if not isinstance(owed, list) or not all(isinstance(item, str) for item in owed):
            problems.append("post.credits: expected a list of strings")
        else:
            kept["credits"] = owed
    title = raw.get("title")
    if title is not None:
        if not isinstance(title, str) or not 0 < len(title.strip()) <= platforms.MAX_POST_TITLE:
            problems.append("post.title: expected 1 to %d characters" % platforms.MAX_POST_TITLE)
        else:
            kept["title"] = " ".join(title.split())
    return kept


def _plain(text) -> str:
    return " ".join((text or "").replace("*", "").replace("`", "").split())


def _join(*parts) -> str:
    """Sentences one after the other, each with its full stop."""
    parts = [part for part in parts if part]
    return " ".join([part if part[-1] in ".!?:…" else part + "." for part in parts[:-1]]
                    + parts[-1:])


def _words(plan) -> Dict[str, str]:
    return WORDS.get(plan.language[:2].lower(), WORDS["en"])


def _hashtags(plan) -> List[str]:
    tags = DEFAULT_HASHTAGS.get(plan.language[:2].lower(), DEFAULT_HASHTAGS["en"])
    own = "#" + "".join(char for char in plan.keyword.lower() if char.isalnum())
    return [own] + [tag for tag in tags if tag != own][:HASHTAGS - 1] if own != "#" else tags


def draft(plan, newer: Optional[Dict] = None) -> Dict:
    """Captions, hashtags, title and pinned comment, written or assembled.

    ``newer`` holds words written since the video was made: they change nothing in it.
    """
    written = dict(getattr(plan, "post", None) or {}, **(newer or {}))
    hook, cta = plan.scenes[0], plan.scenes[-1]
    title = _plain(hook.title or hook.headline or hook.voice or plan.project)
    closing = _plain(cta.title or cta.headline)
    spoken = [_plain(scene.voice) for scene in plan.scenes if scene.voice]
    command = _plain(cta.subtitle)
    options = [
        _join(title, closing),
        " ".join(spoken[:2]) or title,
        _join(spoken[-1] if spoken else closing, command),
    ]
    return {
        "captions": written.get("captions") or options,
        "hashtags": written.get("hashtags")
        or _hashtags(plan),
        "title": written.get("title", ""),
        "keyword": plan.keyword,
        "pinned_comment": written.get("pinned_comment")
        or "\n".join(part for part in (command, _words(plan)["question"]) if part),
        "assembled": [key for key in ("captions", "hashtags", "pinned_comment")
                      if key not in written],
    }


def credits(plan, pictures: Sequence[Dict] = (), track=None) -> List[str]:
    """Every attribution this video owes, one line each."""
    words = _words(plan)
    lines = []
    selection = getattr(track, "selection", None)
    if getattr(selection, "credit", None) and track.available:
        lines.append("%s : %s" % (words["voice"], selection.credit))
    music = getattr(plan, "music", None)
    if music:
        lines.append("%s : %s, %s (%s)" % (words["music"], music["title"], music["licence"],
                                           music["source"]))
    lines += ["%s : %s" % (words["pictures"], line) for line in plan.post.get("credits", ())]
    if pictures:
        from democut import web_assets
        lines += web_assets.credits(pictures)
    return lines


def thanks(plan) -> List[str]:
    """The line that names DemoCut, where the user asked for it."""
    return [signing.thanks(plan.language)] if plan.post.get("credit") else []


def voice_kind(voice: Optional[Dict]) -> str:
    """What a viewer has to be told, from the voice of a render report: ``synthetic``,
    ``cloned``, ``recorded``, ``supplied`` or ``none``."""
    from democut import elevenlabs, neural

    chosen = (voice or {}).get("selection") or {}
    if not (voice or {}).get("available"):
        return "none"
    name = chosen.get("engine")
    if name in neural.CREDITS and neural.is_sample(chosen.get("voice")):
        return "cloned"
    if name == "elevenlabs" and chosen.get("voice") not in elevenlabs.VOICES:
        return "supplied"       # by its number: a library voice or somebody's own
    # Files somebody made elsewhere: only that person knows how.
    return {"recorded": "recorded", "files": "supplied"}.get(name, "synthetic")


def write(plan, path: Path, cues, pictures: Sequence[Dict] = (), track=None) -> None:
    """A draft the operator edits before posting. Nothing is published.

    ``post.md`` is for a person, ``post.json`` beside it for the Studio.
    """
    kit = draft(plan)
    voice = voice_kind(track.to_dict() if track else None)
    owed = credits(plan, pictures, track)
    promotes = plan.post.get("promotes")
    plat.write_text(path.with_suffix(".json"), json.dumps(dict(
        kit, language=plan.language, voice=voice, credits=owed), indent=2, ensure_ascii=False) + "\n")
    hook = plan.scenes[0]
    lines = ["# %s" % _plain(hook.title or hook.headline or plan.project), "",
             "Draft only. %s: copy, edit, post yourself."
             % ("DemoCut never publishes anything" if endcard.branded(plan)
                else "Nothing has been published"), ""]
    if kit["assembled"]:
        lines += ["Assembled from the plan's own sentences, rewrite before posting: %s."
                  % ", ".join(kit["assembled"]), ""]
    lines += ["## Captions (pick one)", ""]
    for number, caption in enumerate(kit["captions"], 1):
        lines += ["%d. %s" % (number, caption)]
    lines += ["", "## Hashtags", "", " ".join(kit["hashtags"]), "",
              "## Pinned comment", "", kit["pinned_comment"], ""]
    selection = getattr(track, "selection", None)
    if selection:
        from democut.voice import RIGHTS_WARNINGS
        warning = RIGHTS_WARNINGS.get(selection.engine.name)
        if warning:
            lines += ["Voice rights: %s (%s)." % (warning, selection.engine.name), ""]
    if owed:
        lines += ["## Credits", "",
                  "Keep these with the post: some licences require them.", ""]
        lines += ["- " + line for line in owed] + [""]
    made = platforms.texts(plan, kit, owed + thanks(plan), promotes)
    known = platforms.facts(plan, voice, promotes, False, False)
    for name, platform in platforms.PLATFORMS.items():
        lines += ["## " + platform["name"], "", "Upload page: %s" % platform["upload"], ""]
        lines += ["Title: " + made[name]["title"], ""] if made[name]["title"] else []
        lines += ["```", made[name]["text"], "```", ""]
        lines += ["- [ ] " + step["text"]
                  for step in platforms.steps(name, known, plan.language)] + [""]
    lines += ["## Spoken script", ""]
    for scene in plan.scenes:
        if scene.voice:
            lines.append("- **%s** (%.1fs): %s" % (scene.id, scene.start_time, scene.voice))
    lines += ["", "## Evidence", ""]
    for scene in plan.scenes:
        lines.append("- `%s` -> %s" % (scene.id, scene.evidence))
    lines += ["", "## Subtitles", "", "%d cues, language `%s`, burned in and in `captions.srt`."
              % (len(cues), plan.language), ""]
    plat.write_text(path, "\n".join(lines))
